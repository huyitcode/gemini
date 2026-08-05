"""
Google One automation using Selenium.

Follows the README specification:
- Headless Chrome via selenium + webdriver-manager
- Mobile emulation: Pixel 10 Pro (390 x 844, pixel ratio 3.0)
- Logs into Gmail, navigates Google One, extracts the Gemini Pro offer link

2FA support added on top of base README design.
"""

import logging
import time
import re
import subprocess
from dataclasses import dataclass
from urllib.parse import urlparse
from typing import Optional

from selenium import webdriver
from selenium.common.exceptions import NoSuchElementException, TimeoutException, WebDriverException
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from webdriver_manager.chrome import ChromeDriverManager

import config
from device_simulator import DeviceProfile

logger = logging.getLogger(__name__)


# ── Result dataclass ──────────────────────────────────────────────────────────

@dataclass
class LoginResult:
    """
    Ket qua sau buoc dang nhap.
    - success=True, needs_2fa=False: dang nhap thanh cong
    - success=False, needs_2fa=True: can ma OTP, driver van mo
    - success=False, needs_2fa=False: dang nhap that bai
    """
    success: bool
    needs_2fa: bool = False
    driver: Optional[webdriver.Chrome] = None
    error: str = ""


# ── Driver factory (theo README) ──────────────────────────────────────────────

def _build_driver(profile: DeviceProfile) -> webdriver.Chrome:
    """
    Tao Headless Chrome WebDriver theo dung README:
    - Mobile emulation: Pixel 10 Pro (390 x 844, pixelRatio 3.0)
    - Dung webdriver-manager de quan ly chromedriver
    - Headless mode
    """
    options = Options()

    if config.HEADLESS:
        options.add_argument("--headless=new")

    # Cac flag can thiet cho moi truong headless (Replit / Windows)
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")
    options.add_argument("--disable-extensions")
    options.add_argument("--disable-infobars")
    options.add_argument("--disable-notifications")
    options.add_argument("--disable-popup-blocking")
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_argument("--log-level=3")

    # User-Agent gia lap Pixel 10 Pro (theo README)
    options.add_argument(f"--user-agent={profile.user_agent}")

    # Mobile emulation theo dung README: 390 x 844, pixelRatio 3.0
    mobile_emulation = {
        "deviceMetrics": {
            "width": 390,
            "height": 844,
            "pixelRatio": 3.0,
        },
        "userAgent": profile.user_agent,
    }
    options.add_experimental_option("mobileEmulation", mobile_emulation)

    # An dau hieu automation
    options.add_experimental_option("excludeSwitches", ["enable-automation", "enable-logging"])
    options.add_experimental_option("useAutomationExtension", False)

    # Dung webdriver-manager de tu tai ChromeDriver dung version (theo README)
    service = Service(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=service, options=options)

    # Xoa dau hieu navigator.webdriver
    driver.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
        "source": "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
    })

    driver.implicitly_wait(config.IMPLICIT_WAIT)
    driver.set_page_load_timeout(config.PAGE_LOAD_TIMEOUT)
    return driver


# ── Helpers ───────────────────────────────────────────────────────────────────

def _wait_for(driver: webdriver.Chrome, by: str, value: str,
               timeout: int = config.WEBDRIVER_TIMEOUT):
    """Doi element xuat hien va co the click."""
    return WebDriverWait(driver, timeout).until(
        EC.element_to_be_clickable((by, value))
    )


def _wait_presence(driver: webdriver.Chrome, by: str, value: str,
                   timeout: int = config.WEBDRIVER_TIMEOUT):
    """Doi element xuat hien trong DOM (khong can clickable)."""
    return WebDriverWait(driver, timeout).until(
        EC.presence_of_element_located((by, value))
    )


def _dismiss_consent_banners(driver: webdriver.Chrome) -> None:
    """Dong cac banner cookie/consent neu co."""
    for selector in (
        'button[aria-label="Accept all"]',
        'button[jsname="higCR"]',
        '#L2AGLb',
        'button:contains("Accept")',
    ):
        try:
            btn = driver.find_element(By.CSS_SELECTOR, selector)
            if btn.is_displayed():
                btn.click()
                time.sleep(1)
                logger.info("Dismissed consent banner: %s", selector)
                break
        except (NoSuchElementException, Exception):
            pass


# ── 2FA detection ─────────────────────────────────────────────────────────────

def _detect_2fa(driver: webdriver.Chrome) -> bool:
    """Kiem tra xem Google co dang yeu cau ma 2FA / OTP khong."""
    otp_selectors = [
        'input[name="totpPin"]',
        'input[id="totpPin"]',
        'input[name="Pin"]',
        'input[id="idvPin"]',
        'input[jsname="SwhxBe"]',
        'input[type="tel"]',
    ]
    for selector in otp_selectors:
        try:
            el = driver.find_element(By.CSS_SELECTOR, selector)
            if el.is_displayed():
                logger.info("2FA detected via input: %s", selector)
                return True
        except NoSuchElementException:
            pass

    try:
        page_text = driver.page_source.lower()
    except Exception:
        return False

    keywords = [
        "2-step verification", "verify it's you", "enter the 6-digit code",
        "google authenticator", "verification code", "authentication code",
        "one-time password", "6-digit",
    ]
    for kw in keywords:
        if kw in page_text:
            logger.info("2FA detected via keyword: '%s'", kw)
            return True

    return False


# ── 2FA submission ────────────────────────────────────────────────────────────

def _submit_2fa_code(driver: webdriver.Chrome, code: str) -> bool:
    """Nhap va submit ma OTP/TOTP."""
    code = code.strip().replace(" ", "")
    otp_selectors = [
        'input[name="totpPin"]', 'input[id="totpPin"]',
        'input[name="Pin"]', 'input[id="idvPin"]',
        'input[jsname="SwhxBe"]', 'input[type="tel"]',
    ]

    otp_field = None
    for sel in otp_selectors:
        try:
            el = driver.find_element(By.CSS_SELECTOR, sel)
            if el.is_displayed():
                otp_field = el
                break
        except NoSuchElementException:
            pass

    if not otp_field:
        try:
            for inp in driver.find_elements(
                By.CSS_SELECTOR, 'input[type="text"],input[type="tel"],input[type="number"]'
            ):
                if inp.is_displayed():
                    otp_field = inp
                    break
        except Exception:
            pass

    if not otp_field:
        logger.error("OTP input field not found")
        return False

    try:
        otp_field.clear()
        otp_field.send_keys(code)
        logger.info("OTP entered")
    except Exception as exc:
        logger.error("Error entering OTP: %s", exc)
        return False

    submit_selectors = [
        "#totpNext", "#idvPreregisteredPhoneNext", "#submitChallenge",
        'button[type="submit"]', '[jsname="LgbsSe"]',
    ]
    for sel in submit_selectors:
        try:
            btn = driver.find_element(By.CSS_SELECTOR, sel)
            if btn.is_displayed():
                btn.click()
                time.sleep(3)
                return True
        except NoSuchElementException:
            pass

    try:
        otp_field.send_keys(Keys.RETURN)
        time.sleep(3)
        return True
    except Exception as exc:
        logger.error("Error submitting OTP: %s", exc)
        return False


# ── Login logic ───────────────────────────────────────────────────────────────

def _gmail_login(driver: webdriver.Chrome, email: str, password: str) -> LoginResult:
    """
    Thuc hien dang nhap Gmail theo dung luong README:
    1. Mo trang dang nhap Google
    2. Nhap email -> Next
    3. Nhap password -> Next
    4. Kiem tra 2FA
    """
    try:
        # Mo trang dang nhap
        driver.get(config.GMAIL_LOGIN_URL)
        time.sleep(2)
        _dismiss_consent_banners(driver)

        # Buoc 1: Nhap email
        logger.info("Waiting for email input... URL: %s", driver.current_url)
        try:
            email_field = _wait_presence(driver, By.CSS_SELECTOR, 'input[type="email"]', timeout=40)
        except TimeoutException:
            # Luu screenshot de debug
            try:
                driver.save_screenshot("debug_login_page.png")
                logger.warning("Email input not found. Screenshot: debug_login_page.png | URL: %s", driver.current_url)
            except Exception:
                pass
            # Thu URL du phong
            logger.info("Trying alternative login URL...")
            driver.get(config.GMAIL_LOGIN_URL_ALT)
            time.sleep(3)
            _dismiss_consent_banners(driver)
            try:
                email_field = _wait_presence(driver, By.CSS_SELECTOR, 'input[type="email"]', timeout=30)
            except TimeoutException:
                try:
                    driver.save_screenshot("debug_login_page2.png")
                except Exception:
                    pass
                return LoginResult(
                    success=False,
                    error=(
                        "Google khong hien form dang nhap (co the bi chan bot). "
                        "Xem file debug_login_page.png de biet them."
                    ),
                    driver=driver,
                )

        email_field.clear()
        email_field.send_keys(email)

        next_btn = _wait_for(driver, By.ID, "identifierNext")
        next_btn.click()
        time.sleep(2)

        # Buoc 2: Nhap password
        try:
            pw_field = _wait_presence(driver, By.CSS_SELECTOR, 'input[type="password"]', timeout=30)
        except TimeoutException:
            return LoginResult(
                success=False,
                error="Khong tim thay o nhap mat khau. Email co the khong ton tai.",
                driver=driver,
            )

        pw_field.clear()
        pw_field.send_keys(password)

        pw_next = _wait_for(driver, By.ID, "passwordNext")
        pw_next.click()
        time.sleep(3)

        # Buoc 3: Kiem tra 2FA
        if _detect_2fa(driver):
            logger.info("2FA required for %s", email)
            return LoginResult(success=False, needs_2fa=True, driver=driver)

        # Kiem tra dang nhap thanh cong
        current_url = driver.current_url
        parsed = urlparse(current_url)
        hostname = parsed.hostname or ""

        # Neu khong con o trang accounts.google.com -> thanh cong
        if "accounts.google.com" not in hostname:
            logger.info("Login successful for %s, URL: %s", email, current_url)
            return LoginResult(success=True, driver=driver)

        # Kiem tra thong bao loi
        try:
            err = driver.find_element(By.CSS_SELECTOR, '[jsname="B34EJ"],[aria-live="assertive"]')
            if err.text:
                return LoginResult(success=False, error=err.text, driver=driver)
        except NoSuchElementException:
            pass

        logger.info("Login appears successful, URL: %s", current_url)
        return LoginResult(success=True, driver=driver)

    except TimeoutException as exc:
        logger.error("Timeout during login: %s", exc)
        return LoginResult(success=False, error="Timeout - Google mat qua lau de phan hoi.", driver=driver)
    except WebDriverException as exc:
        logger.error("WebDriver error: %s", exc)
        return LoginResult(success=False, error=str(exc)[:200], driver=driver)


# ── Offer detection ───────────────────────────────────────────────────────────

def _extract_payment_link(driver: webdriver.Chrome) -> Optional[str]:
    """Quét trang hien tai de tim link offer Gemini Pro."""
    keywords = config.GEMINI_OFFER_KEYWORDS

    for link in driver.find_elements(By.TAG_NAME, "a"):
        try:
            text = (link.text + " " + (link.get_attribute("aria-label") or "")).lower()
            href = link.get_attribute("href") or ""
            if any(kw in text for kw in keywords) and href:
                logger.info("Offer link found via text: %s", href)
                return href
        except Exception:
            continue

    url_pattern = re.compile(r"(gemini|upgrade|activate|offer|redeem|trial|checkout)", re.IGNORECASE)
    for link in driver.find_elements(By.TAG_NAME, "a"):
        try:
            href = link.get_attribute("href") or ""
            if url_pattern.search(href):
                logger.info("Offer link found via URL: %s", href)
                return href
        except Exception:
            continue

    return None


def _navigate_google_one(driver: webdriver.Chrome) -> Optional[str]:
    """Di chuyen den Google One va tim link offer."""
    for url in (config.GOOGLE_ONE_URL, config.GOOGLE_ONE_OFFERS_URL):
        try:
            logger.info("Navigating to %s", url)
            driver.get(url)
            time.sleep(3)
            _dismiss_consent_banners(driver)

            link = _extract_payment_link(driver)
            if link:
                return link
        except (TimeoutException, WebDriverException) as exc:
            logger.warning("Error at %s: %s", url, exc)

    return None


# ── Driver cleanup ────────────────────────────────────────────────────────────

def abort_driver(driver) -> None:
    """Dong driver an toan."""
    if driver:
        try:
            driver.quit()
        except Exception:
            pass


# ── Public API ────────────────────────────────────────────────────────────────

class GoogleAutomationError(Exception):
    """Loi khong the phuc hoi trong automation."""


def start_gemini_check(email: str, password: str, device: DeviceProfile) -> LoginResult:
    """
    Buoc 1: Khoi dong Chrome va dang nhap.

    Returns LoginResult:
    - needs_2fa=True  -> driver van mo, cho ma OTP
    - success=True    -> dang nhap xong, dung complete_with_2fa()
    - success=False   -> loi, driver da dong
    """
    driver = None
    try:
        logger.info("Starting WebDriver for session %s", device.session_id)
        driver = _build_driver(device)
        result = _gmail_login(driver, email, password)

        if result.needs_2fa:
            return result

        if not result.success:
            abort_driver(driver)
            result.driver = None
            return result

        return result

    except WebDriverException as exc:
        abort_driver(driver)
        raise GoogleAutomationError(f"Khong the khoi dong trinh duyet: {exc}") from exc


def complete_with_2fa(driver: webdriver.Chrome, otp_code: Optional[str] = None) -> Optional[str]:
    """
    Buoc 2: Submit ma 2FA (neu co) roi tim offer link.
    Luon dong driver khi xong.
    """
    try:
        if otp_code:
            submitted = _submit_2fa_code(driver, otp_code)
            if not submitted:
                raise GoogleAutomationError("Khong the nhap ma 2FA. Vui long thu lai.")
            time.sleep(2)
            if "accounts.google.com" in driver.current_url and _detect_2fa(driver):
                raise GoogleAutomationError("Ma 2FA khong dung hoac da het han.")
            logger.info("2FA OK, URL: %s", driver.current_url)

        return _navigate_google_one(driver)

    finally:
        abort_driver(driver)


def check_gemini_offer(email: str, password: str, device: DeviceProfile) -> Optional[str]:
    """Entry point cho tai khoan khong co 2FA."""
    result = start_gemini_check(email, password, device)

    if result.needs_2fa:
        abort_driver(result.driver)
        raise GoogleAutomationError(
            "Tai khoan yeu cau xac minh 2 buoc. Dung /check_offer de nhap ma OTP."
        )

    if not result.success:
        raise GoogleAutomationError(result.error or "Dang nhap that bai.")

    return complete_with_2fa(result.driver)
