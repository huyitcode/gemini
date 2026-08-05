"""
Telegram Bot entry point for the Pixel 10 Pro Google One Gemini Bot.

Commands:
  /start        â€“ Show welcome message and available commands
  /login        â€“ Begin credential capture flow (email â†’ password)
  /check_offer  â€“ Run Google One automation and look for Gemini Pro offer
                  (tá»± Ä‘á»™ng há»i mÃ£ 2FA náº¿u tÃ i khoáº£n cÃ³ báº­t xÃ¡c minh 2 bÆ°á»›c)
  /get_link     â€“ Show the last captured offer link
  /status       â€“ Show current session status and device profile
  /cancel       â€“ Cancel any ongoing conversation
"""

import logging
import os
import sys

from telegram import Update, ReplyKeyboardRemove
from telegram.ext import (
    Application,
    CommandHandler,
    ConversationHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

import pyotp

import config
from device_simulator import create_device_profile
from google_automation import (
    GoogleAutomationError,
    check_gemini_offer,
    start_gemini_check,
    complete_with_2fa,
    abort_driver,
)

# â”€â”€ Logging â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
logging.basicConfig(level=config.LOG_LEVEL, format=config.LOG_FORMAT)
logger = logging.getLogger(__name__)

# â”€â”€ Conversation states â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
AWAIT_EMAIL, AWAIT_PASSWORD, AWAIT_TOTP, AWAIT_2FA = range(4)


# â”€â”€ Helpers â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

def _get_session(chat_id: int) -> dict:
    """Return (creating if absent) the session dict for *chat_id*."""
    if chat_id not in config.SESSION_STORE:
        config.SESSION_STORE[chat_id] = {}
    return config.SESSION_STORE[chat_id]


def _cleanup_driver(session: dict) -> None:
    """ÄÃ³ng driver cÃ²n láº¡i trong session (náº¿u cÃ³) vÃ  xÃ³a khá»i session."""
    driver = session.pop("pending_driver", None)
    if driver:
        abort_driver(driver)


# â”€â”€ Handlers â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Send welcome message with command menu."""
    await update.message.reply_text(
        "ðŸ¤– *Pixel 10 Pro Google One Bot*\n\n"
        "This bot simulates a Google Pixel 10 Pro (Android 16) device, "
        "logs into your Google account, and retrieves the *12-month free "
        "Gemini Pro* offer link from Google One.\n\n"
        "ðŸ“‹ *Available Commands:*\n"
        "â€¢ /login â€“ Enter your Gmail credentials\n"
        "â€¢ /check\\_offer â€“ Detect the Gemini Pro offer\n"
        "â€¢ /get\\_link â€“ Show the last captured offer link\n"
        "â€¢ /status â€“ View current session & device info\n\n"
        "âš ï¸ *Privacy Note:* Credentials are held in memory only for the "
        "duration of the session and never stored persistently.",
        parse_mode=None,
    )


# â”€â”€ /login conversation â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

async def login_start(update: Update,
                      context: ContextTypes.DEFAULT_TYPE) -> int:
    """Begin the login conversation â€“ ask for email."""
    await update.message.reply_text(
        "ðŸ“§ Please enter your Gmail address:",
        reply_markup=ReplyKeyboardRemove(),
    )
    return AWAIT_EMAIL


async def login_email(update: Update,
                      context: ContextTypes.DEFAULT_TYPE) -> int:
    """Store the email and ask for password."""
    email = update.message.text.strip()
    context.user_data["pending_email"] = email
    await update.message.reply_text(
        f"âœ… Email received: `{email}`\n\nðŸ”’ Now enter your password:",
        parse_mode=None,
    )
    return AWAIT_PASSWORD


async def login_password(update: Update,
                         context: ContextTypes.DEFAULT_TYPE) -> int:
    """Store password and ask for TOTP secret key."""
    password = update.message.text.strip()
    context.user_data["pending_password"] = password

    # XÃ³a tin nháº¯n chá»©a máº­t kháº©u Ä‘á»ƒ báº£o máº­t
    try:
        await update.message.delete()
    except Exception:
        pass

    await context.bot.send_message(
        chat_id=update.effective_chat.id,
        text=(
            "âœ… Password received.\n\n"
            "ðŸ” *BÆ°á»›c cuá»‘i â€“ MÃ£ 2FA (TOTP Secret)*\n\n"
            "Náº¿u tÃ i khoáº£n cÃ³ báº­t *XÃ¡c minh 2 bÆ°á»›c*, hÃ£y nháº­p "
            "*TOTP Secret Key* (chuá»—i kÃ½ tá»± dÃ¹ng Ä‘á»ƒ setup Google Authenticator).\n\n"
            "ðŸ“Œ CÃ¡ch láº¥y Secret Key:\n"
            "1. VÃ o myaccount.google.com â†’ Báº£o máº­t â†’ XÃ¡c minh 2 bÆ°á»›c\n"
            "2. Chá»n á»¨ng dá»¥ng xÃ¡c thá»±c â†’ Thiáº¿t láº­p â†’ *KhÃ´ng thá»ƒ quÃ©t?*\n"
            "3. Copy chuá»—i chá»¯ cÃ¡i dÃ i (vÃ­ dá»¥: `JBSWY3DPEHPK3PXP`)\n\n"
            "_GÃµ /skip náº¿u khÃ´ng cÃ³ 2FA hoáº·c muá»‘n bá» qua._"
        ),
        parse_mode=None,
    )
    return AWAIT_TOTP


async def login_totp(update: Update,
                     context: ContextTypes.DEFAULT_TYPE) -> int:
    """Validate vÃ  lÆ°u TOTP secret, hoÃ n táº¥t login."""
    chat_id = update.effective_chat.id
    totp_secret = update.message.text.strip().replace(" ", "").upper()

    # XÃ³a tin nháº¯n chá»©a secret
    try:
        await update.message.delete()
    except Exception:
        pass

    # Validate secret báº±ng pyotp
    try:
        totp = pyotp.TOTP(totp_secret)
        current_code = totp.now()
    except Exception:
        await context.bot.send_message(
            chat_id=chat_id,
            text=(
                "âŒ *TOTP Secret khÃ´ng há»£p lá»‡!*\n\n"
                "Vui lÃ²ng kiá»ƒm tra láº¡i chuá»—i secret key vÃ  thá»­ láº¡i.\n"
                "_Hoáº·c gÃµ /skip Ä‘á»ƒ bá» qua 2FA._"
            ),
            parse_mode=None,
        )
        return AWAIT_TOTP

    return await _finalize_login(update, context, chat_id, totp_secret=totp_secret)


async def login_skip_totp(update: Update,
                          context: ContextTypes.DEFAULT_TYPE) -> int:
    """Bá» qua bÆ°á»›c 2FA â€“ lÆ°u session khÃ´ng cÃ³ TOTP secret."""
    chat_id = update.effective_chat.id
    return await _finalize_login(update, context, chat_id, totp_secret=None)


async def _finalize_login(update: Update,
                           context: ContextTypes.DEFAULT_TYPE,
                           chat_id: int,
                           totp_secret: str | None) -> int:
    """LÆ°u toÃ n bá»™ thÃ´ng tin Ä‘Äƒng nháº­p vÃ o session vÃ  káº¿t thÃºc conversation."""
    email = context.user_data.pop("pending_email", "")
    password = context.user_data.pop("pending_password", "")

    session = _get_session(chat_id)
    session["email"] = email
    session["password"] = password
    session["totp_secret"] = totp_secret
    session["device"] = create_device_profile()
    session["offer_link"] = None

    totp_status = "âœ… TOTP Secret Ä‘Ã£ lÆ°u" if totp_secret else "âš ï¸ KhÃ´ng cÃ³ 2FA"

    await context.bot.send_message(
        chat_id=chat_id,
        text=(
            "âœ… *ÄÄƒng nháº­p thÃ nh cÃ´ng!*\n\n"
            f"ðŸ“§ Email: `{email}`\n"
            f"ðŸ” 2FA: {totp_status}\n\n"
            + session["device"].summary()
            + "\n\nDÃ¹ng /check\\_offer Ä‘á»ƒ tÃ¬m offer Gemini Pro."
        ),
        parse_mode=None,
    )
    return ConversationHandler.END


async def login_cancel(update: Update,
                       context: ContextTypes.DEFAULT_TYPE) -> int:
    """Cancel the login conversation."""
    context.user_data.pop("pending_email", None)
    context.user_data.pop("pending_password", None)
    await update.message.reply_text(
        "âŒ Login cancelled.",
        reply_markup=ReplyKeyboardRemove(),
    )
    return ConversationHandler.END


# â”€â”€ /check_offer â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

async def check_offer(update: Update,
                      context: ContextTypes.DEFAULT_TYPE) -> int:
    """Run Google One automation and report the result. Handles 2FA inline."""
    chat_id = update.effective_chat.id
    session = _get_session(chat_id)

    if not session.get("email") or not session.get("password"):
        await update.message.reply_text(
            "âš ï¸ No credentials found. Please use /login first."
        )
        return ConversationHandler.END

    device = session.get("device")
    if not device:
        device = create_device_profile()
        session["device"] = device

    # ÄÃ³ng driver cÅ© náº¿u cÃ²n sÃ³t láº¡i
    _cleanup_driver(session)

    await update.message.reply_text(
        "â³ Launching Pixel 10 Pro device simulator and logging inâ€¦\n"
        "This may take up to 60 seconds."
    )

    try:
        result = start_gemini_check(session["email"], session["password"], device)
    except GoogleAutomationError as exc:
        await update.message.reply_text(f"âŒ *Error:* {exc}", parse_mode=None)
        return ConversationHandler.END
    except Exception as exc:
        logger.exception("Unexpected error in check_offer for chat %s", chat_id)
        await update.message.reply_text(f"âŒ An unexpected error occurred: {exc}")
        return ConversationHandler.END

    # â”€â”€ TrÆ°á»ng há»£p cáº§n 2FA â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    if result.needs_2fa:
        totp_secret = session.get("totp_secret")
        if totp_secret:
            # Tá»± Ä‘á»™ng generate mÃ£ OTP tá»« secret Ä‘Ã£ lÆ°u
            try:
                otp_code = pyotp.TOTP(totp_secret).now()
                logger.info("Auto-generated OTP code for chat %s", chat_id)
            except Exception as exc:
                abort_driver(result.driver)
                await update.message.reply_text(
                    f"âŒ KhÃ´ng thá»ƒ táº¡o mÃ£ 2FA tá»± Ä‘á»™ng: {exc}\n"
                    "Vui lÃ²ng /login láº¡i vÃ  kiá»ƒm tra TOTP secret.",
                )
                return ConversationHandler.END

            await update.message.reply_text(
                "ðŸ” PhÃ¡t hiá»‡n 2FA â€“ Ä‘ang tá»± Ä‘á»™ng Ä‘iá»n mÃ£ OTPâ€¦"
            )
            try:
                offer_link = complete_with_2fa(result.driver, otp_code=otp_code)
            except GoogleAutomationError as exc:
                await update.message.reply_text(
                    f"âŒ *Lá»—i 2FA:* {exc}", parse_mode=None
                )
                return ConversationHandler.END
            await _send_offer_result(update, session, offer_link)
            return ConversationHandler.END
        else:
            # KhÃ´ng cÃ³ secret â†’ há»i ngÆ°á»i dÃ¹ng nháº­p code thá»§ cÃ´ng
            session["pending_driver"] = result.driver
            await update.message.reply_text(
                "ðŸ” *XÃ¡c minh 2 bÆ°á»›c (2FA) Ä‘Æ°á»£c yÃªu cáº§u!*\n\n"
                "Báº¡n chÆ°a lÆ°u TOTP Secret. Vui lÃ²ng má»Ÿ *Google Authenticator* "
                "vÃ  gá»­i mÃ£ *6 chá»¯ sá»‘* hiá»‡n táº¡i vÃ o Ä‘Ã¢y:\n\n"
                "_GÃµ /cancel Ä‘á»ƒ há»§y._",
                parse_mode=None,
            )
            return AWAIT_2FA

    # â”€â”€ ÄÄƒng nháº­p tháº¥t báº¡i â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    if not result.success:
        abort_driver(result.driver)
        await update.message.reply_text(
            f"âŒ *Login failed:* {result.error or 'Check your credentials.'}",
            parse_mode=None,
        )
        return ConversationHandler.END

    # â”€â”€ ÄÄƒng nháº­p thÃ nh cÃ´ng, khÃ´ng cáº§n 2FA â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    try:
        offer_link = complete_with_2fa(result.driver, otp_code=None)
    except GoogleAutomationError as exc:
        await update.message.reply_text(f"âŒ *Error:* {exc}", parse_mode=None)
        return ConversationHandler.END
    except Exception as exc:
        logger.exception("Unexpected error navigating Google One for chat %s", chat_id)
        await update.message.reply_text(f"âŒ An unexpected error occurred: {exc}")
        return ConversationHandler.END

    await _send_offer_result(update, session, offer_link)
    return ConversationHandler.END


async def receive_2fa_code(update: Update,
                           context: ContextTypes.DEFAULT_TYPE) -> int:
    """Nháº­n mÃ£ 2FA tá»« ngÆ°á»i dÃ¹ng vÃ  hoÃ n táº¥t quÃ¡ trÃ¬nh Ä‘Äƒng nháº­p."""
    chat_id = update.effective_chat.id
    session = _get_session(chat_id)
    otp_code = update.message.text.strip()

    driver = session.pop("pending_driver", None)
    if not driver:
        await update.message.reply_text(
            "âš ï¸ PhiÃªn 2FA Ä‘Ã£ háº¿t háº¡n. Vui lÃ²ng dÃ¹ng /check\\_offer láº¡i.",
            parse_mode=None,
        )
        return ConversationHandler.END

    # XÃ³a tin nháº¯n chá»©a mÃ£ OTP Ä‘á»ƒ báº£o máº­t
    try:
        await update.message.delete()
    except Exception:
        pass

    await context.bot.send_message(
        chat_id=chat_id,
        text="ðŸ”„ Äang xÃ¡c minh mÃ£ 2FA vÃ  tÃ¬m kiáº¿m offerâ€¦",
    )

    try:
        offer_link = complete_with_2fa(driver, otp_code=otp_code)
    except GoogleAutomationError as exc:
        await context.bot.send_message(
            chat_id=chat_id,
            text=f"âŒ *Lá»—i 2FA:* {exc}\n\nVui lÃ²ng dÃ¹ng /check\\_offer Ä‘á»ƒ thá»­ láº¡i.",
            parse_mode=None,
        )
        return ConversationHandler.END
    except Exception as exc:
        logger.exception("Unexpected error in 2FA for chat %s", chat_id)
        await context.bot.send_message(
            chat_id=chat_id,
            text=f"âŒ Lá»—i khÃ´ng mong Ä‘á»£i: {exc}",
        )
        return ConversationHandler.END

    await _send_offer_result_by_id(context, chat_id, session, offer_link)
    return ConversationHandler.END


async def cancel_2fa(update: Update,
                     context: ContextTypes.DEFAULT_TYPE) -> int:
    """Há»§y luá»“ng 2FA vÃ  Ä‘Ã³ng driver."""
    chat_id = update.effective_chat.id
    session = _get_session(chat_id)
    _cleanup_driver(session)
    await update.message.reply_text(
        "âŒ ÄÃ£ há»§y xÃ¡c minh 2FA.",
        reply_markup=ReplyKeyboardRemove(),
    )
    return ConversationHandler.END


# â”€â”€ Helper gá»­i káº¿t quáº£ offer â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

async def _send_offer_result(update: Update, session: dict,
                              offer_link: str | None) -> None:
    if offer_link:
        session["offer_link"] = offer_link
        await update.message.reply_text(
            "ðŸŽ‰ *Gemini Pro Offer Found!*\n\n"
            "Click the link below to activate your 12-month free Gemini Pro:\n\n"
            f"ðŸ”— {offer_link}\n\n"
            "_Use /get\\_link to retrieve this link again._",
            parse_mode=None,
        )
    else:
        await update.message.reply_text(
            "ðŸ˜” No active Gemini Pro offer was detected on your Google One "
            "account at this time.\n\n"
            "The offer may not be available for your account region or may "
            "have already been activated. Try again later."
        )


async def _send_offer_result_by_id(context: ContextTypes.DEFAULT_TYPE,
                                    chat_id: int, session: dict,
                                    offer_link: str | None) -> None:
    if offer_link:
        session["offer_link"] = offer_link
        await context.bot.send_message(
            chat_id=chat_id,
            text=(
                "ðŸŽ‰ *Gemini Pro Offer Found!*\n\n"
                "Click the link below to activate your 12-month free Gemini Pro:\n\n"
                f"ðŸ”— {offer_link}\n\n"
                "_Use /get\\_link to retrieve this link again._"
            ),
            parse_mode=None,
        )
    else:
        await context.bot.send_message(
            chat_id=chat_id,
            text=(
                "ðŸ˜” No active Gemini Pro offer was detected on your Google One "
                "account at this time.\n\n"
                "The offer may not be available for your account region or may "
                "have already been activated. Try again later."
            ),
        )


# â”€â”€ /get_link â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

async def get_link(update: Update,
                   context: ContextTypes.DEFAULT_TYPE) -> None:
    """Return the last captured offer link for this session."""
    chat_id = update.effective_chat.id
    session = _get_session(chat_id)
    link = session.get("offer_link")

    if link:
        await update.message.reply_text(
            f"ðŸ”— *Last captured offer link:*\n\n{link}",
            parse_mode=None,
        )
    else:
        await update.message.reply_text(
            "â„¹ï¸ No offer link has been captured yet. "
            "Use /check\\_offer to search for the Gemini Pro offer.",
            parse_mode=None,
        )


# â”€â”€ /status â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

async def status(update: Update,
                 context: ContextTypes.DEFAULT_TYPE) -> None:
    """Show current session and device profile summary."""
    chat_id = update.effective_chat.id
    session = _get_session(chat_id)

    if not session:
        await update.message.reply_text(
            "â„¹ï¸ No active session. Use /login to get started."
        )
        return

    email = session.get("email", "â€”")
    has_creds = bool(session.get("email") and session.get("password"))
    offer_link = session.get("offer_link")
    device = session.get("device")
    pending_2fa = bool(session.get("pending_driver"))

    lines = [
        "ðŸ“Š *Session Status*\n",
        f"Account: `{email}`",
        f"Credentials loaded: {'âœ…' if has_creds else 'âŒ'}",
        f"Offer link captured: {'âœ…' if offer_link else 'âŒ'}",
        f"Waiting for 2FA: {'ðŸ” YES â€“ send your OTP code now' if pending_2fa else 'â€”'}",
    ]

    if device:
        lines.append("\n" + device.summary())

    await update.message.reply_text(
        "\n".join(lines),
        parse_mode=None,
    )


# â”€â”€ Application setup â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

def main() -> None:
    token = config.TELEGRAM_BOT_TOKEN
    if not token:
        logger.error(
            "TELEGRAM_BOT_TOKEN environment variable is not set. "
            "Set it in the .env file and restart."
        )
        sys.exit(1)

    app = Application.builder().token(token).build()

    # /login conversation
    login_conv = ConversationHandler(
        entry_points=[CommandHandler("login", login_start)],
        states={
            AWAIT_EMAIL: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, login_email)
            ],
            AWAIT_PASSWORD: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, login_password)
            ],
            AWAIT_TOTP: [
                CommandHandler("skip", login_skip_totp),
                MessageHandler(filters.TEXT & ~filters.COMMAND, login_totp),
            ],
        },
        fallbacks=[CommandHandler("cancel", login_cancel)],
    )

    # /check_offer conversation (bao gá»“m bÆ°á»›c 2FA inline)
    check_offer_conv = ConversationHandler(
        entry_points=[CommandHandler("check_offer", check_offer)],
        states={
            AWAIT_2FA: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_2fa_code)
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel_2fa)],
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(login_conv)
    app.add_handler(check_offer_conv)
    app.add_handler(CommandHandler("get_link", get_link))
    app.add_handler(CommandHandler("status", status))

    logger.info("Bot is running. Press Ctrl-C to stop.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()

