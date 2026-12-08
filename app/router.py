import logging
from html import escape

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, Message
from botspot import get_message_aggregator
from botspot.commands_menu import add_command
from tg_kit import adeliver, amark_done, asend_card, buttons

from app._app import App
from app.capture import capture_batch
from app.compress import compress_post
from app.formats import FORMATS, POST_KEY, produce
from app.post import CAPTION_LIMIT, caption_html, link_words, plan_compact, send_as_post, send_plan
from app.store import get_doc, get_prefs, save_doc
from app.titler import STYLES, ensure_title, generate_title

router = Router()
app = App()
log = logging.getLogger(__name__)

_GAP = "<p>⠀</p>"
_FORMAT_ICONS = {
    "post": "rocket",
    "markdown": "edit",
    "html": "globe",
    "plaintext": "doc",
    "telegraph": "link",
}
_TITLE_ICONS = {"concise": "skip", "descriptive": "doc", "catchy": "spark", "emoji": "star"}


def _format_label(key: str) -> str:
    return FORMATS[key][0].split(" ", 1)[-1]


def _format_keyboard(*, fit: str = "", skip: str = "") -> str:
    formats = [
        buttons.spec(_format_label(key), data=f"fmt:{key}", icon=_FORMAT_ICONS.get(key))
        for key in FORMATS
        if key != skip
    ]
    title = buttons.spec("Title (AI)", data="title:", icon="wand")
    controls = ""
    if fit:
        fit_button = buttons.spec("Fit into one post (AI)", data="fit:", icon="skip")
        controls += fit + buttons.row_html(buttons.row([fit_button]))
        controls += _GAP
    return (
        controls
        + "<p><b>{grid} Formats</b></p>"
        + "".join(buttons.row_html(row) for row in buttons.rows(formats))
        + _GAP
        + "<p>Generate a headline for the post or export.</p>"
        + buttons.row_html(buttons.row([title]))
    )


def _title_keyboard() -> str:
    styles = [
        buttons.spec(label.split(" ", 1)[-1], data=f"titlestyle:{key}", icon=_TITLE_ICONS.get(key))
        for key, (label, _) in STYLES.items()
    ]
    return "".join(buttons.row_html(row) for row in buttons.rows(styles))


async def _mark_done(cb: CallbackQuery) -> None:
    try:
        await amark_done(cb.bot.token, cb.message.chat.id, cb.message.message_id, cb.data)
    except Exception:
        log.exception("Could not update formatter card for callback %s", cb.data)


@add_command("start", "Start the bot")
@router.message(CommandStart())
async def start_handler(message: Message):
    await adeliver(
        message.bot.token,
        message.chat.id,
        f"<p><b>{{rocket}} {escape(app.name)}</b></p>"
        "<p>Forward text, photos, video notes or voice messages to make a post you can share.</p>"
        + _GAP
        + "<p><b>{grid} What you can export</b></p>"
        "<p>Make a Telegram post with bold sender names and photos in an album, "
        "or export to Markdown, HTML, plain text or Telegraph. See /help for details.</p>",
    )


@add_command("help", "How it works")
@router.message(Command("help"))
async def help_handler(message: Message):
    fmt_lines = "".join(f"<li>{_format_label(key)}</li>" for key in FORMATS)
    await adeliver(
        message.bot.token,
        message.chat.id,
        "<p><b>{mail} Capture messages</b></p>"
        "<p>Forward or send a batch of messages, including albums. They become one document.</p>"
        + _GAP
        + f"<p><b>{{grid}} Formats</b></p><ul>{fmt_lines}</ul>"
        "<p>Tap <b>Title (AI)</b> to generate a headline in a style you pick.</p>"
        + _GAP
        + "<p><b>{question} Commands</b></p>"
        "<ul><li>/format to reformat the last batch</li>"
        "<li>/settings for the default format, media handling and Telegraph token</li></ul>",
    )


@add_command("format", "Re-format the last captured batch")
@router.message(Command("format"))
async def format_handler(message: Message):
    doc = get_doc(message.from_user.id)
    if not doc:
        await adeliver(
            message.bot.token, message.chat.id,
            "<p><b>{mail} Nothing captured yet</b></p><p>Forward some messages to get started.</p>",
        )
        return
    await asend_card(
        message.bot.token, message.chat.id,
        f"<p><b>{{mail}} Last capture</b></p><p>Choose an output for {len(doc.blocks)} captured messages.</p>"
        + _GAP + _format_keyboard(),
    )


@router.message()
async def capture_handler(message: Message, state: FSMContext):
    if message.text and message.text.startswith("/"):
        return
    batch = await get_message_aggregator().collect(message)
    if batch is None:
        return

    doc = capture_batch(batch)
    uid = message.from_user.id if message.from_user else message.chat.id
    save_doc(uid, doc)

    prefs = get_prefs(uid)
    default = prefs.get("default_format")
    if default in FORMATS:
        await _dispatch(message, default, doc, prefs, state)
        return

    await asend_card(
        message.bot.token, message.chat.id,
        "<p><b>{mail} Capture ready</b></p>"
        f"<p>{len(doc.blocks)} messages · {doc.n_media} media attachments</p>"
        + _GAP + _format_keyboard(),
    )


@router.callback_query(F.data.startswith("fmt:"))
async def on_format(cb: CallbackQuery, state: FSMContext):
    key = cb.data.split(":", 1)[1]
    doc = get_doc(cb.from_user.id)
    if not doc:
        await cb.answer("Nothing captured. Forward messages first.", show_alert=True)
        return
    if key not in FORMATS:
        await cb.answer("Unknown format.")
        return
    await cb.answer(f"Rendering {_format_label(key)}…")
    if await _dispatch(cb.message, key, doc, get_prefs(cb.from_user.id), state):
        await _mark_done(cb)


@router.callback_query(F.data == "title:")
async def on_title(cb: CallbackQuery):
    if not get_doc(cb.from_user.id):
        await cb.answer("Nothing captured. Forward messages first.", show_alert=True)
        return
    await cb.answer()
    result = await asend_card(
        cb.bot.token, cb.message.chat.id,
        "<p><b>{brush} Title (AI)</b></p><p>Choose a headline style.</p>" + _title_keyboard(),
    )
    if result.get("ok"):
        await _mark_done(cb)


@router.callback_query(F.data.startswith("titlestyle:"))
async def on_title_style(cb: CallbackQuery):
    style = cb.data.split(":", 1)[1]
    doc = get_doc(cb.from_user.id)
    if not doc:
        await cb.answer("Nothing captured. Forward messages first.", show_alert=True)
        return
    await cb.answer("Generating title…")
    try:
        title = await generate_title(doc, style)
    except Exception:
        log.exception("Title generation failed")
        await _error(cb.message, "Couldn’t generate a title")
        return
    doc.title_override = title
    await _mark_done(cb)
    await asend_card(
        cb.bot.token, cb.message.chat.id,
        f"<p><b>{{brush}} {link_words(escape(title))}</b></p>"
        "<p>This title will appear on the post, Telegraph page and file exports.</p>"
        + _GAP + _format_keyboard(),
    )


async def _error(message: Message, heading: str) -> None:
    await adeliver(message.bot.token, message.chat.id, f"<p><b>{{warn}} {heading}</b></p>")


async def _post_error(message: Message) -> None:
    await asend_card(
        message.bot.token,
        message.chat.id,
        "<p><b>{warn} Couldn’t build the post</b></p>"
        "<p>You can still export the captured messages in another format.</p>"
        + _GAP + _format_keyboard(skip=POST_KEY),
    )


async def _dispatch(message: Message, key: str, doc, prefs: dict, state: FSMContext) -> bool:
    if key == POST_KEY:
        try:
            plan = await send_as_post(message, doc)
        except Exception:
            log.exception("Post delivery failed")
            await _post_error(message)
            return False
        await _post_footer(message, plan)
        return True
    await ensure_title(doc)
    return await _emit(message, key, doc, prefs)


async def _post_footer(message: Message, plan) -> None:
    """Keep the controls on their own card so the post can be forwarded without buttons."""
    if plan.n_messages <= 1:
        text = "<p>Forward the post above.</p>"
    else:
        text = f"<p>Select all {plan.n_messages} parts above and forward them in order.</p>"
    fit = ""
    if plan.overflow:
        fit = (
            "<p><b>{brush} Shorten the post</b></p>"
            f"<p>The text is {plan.text_len} characters and Telegram allows {CAPTION_LIMIT} "
            "under photos. Use AI to shorten it while keeping links, names, numbers and dates.</p>"
        )
    await asend_card(
        message.bot.token, message.chat.id,
        "<p><b>{check} Post ready</b></p>" + text + _GAP + _format_keyboard(fit=fit, skip=POST_KEY),
    )


@router.callback_query(F.data == "fit:")
async def on_fit(cb: CallbackQuery):
    doc = get_doc(cb.from_user.id)
    if not doc:
        await cb.answer("Nothing captured. Forward messages first.", show_alert=True)
        return
    await cb.answer("Shortening…")
    try:
        caption = await compress_post(doc)
    except Exception:
        log.exception("Post shortening failed")
        await _error(cb.message, "Couldn’t shorten the text")
        return
    plan = plan_compact(doc, caption)
    try:
        await send_plan(cb.message.chat.id, plan)
    except Exception:
        log.exception("Shortened post delivery failed")
        await _post_error(cb.message)
        return
    await _mark_done(cb)
    await asend_card(
        cb.bot.token, cb.message.chat.id,
        "<p><b>{check} Shortened post ready</b></p>"
        "<p>Read the AI rewrite before forwarding. You can also use the full text.</p>"
        + buttons.row_html(buttons.row([buttons.spec("Full text instead", data=f"fmt:{POST_KEY}", icon="retry")])),
    )


async def _emit(message: Message, key: str, doc, prefs: dict) -> bool:
    label = _format_label(key)
    try:
        out = await produce(key, doc, prefs)
        if out.kind == "file" and out.data is not None:
            card = f"<p><b>{{check}} {label} export</b></p><p>{link_words(escape(doc.display_title))}</p>"
            await message.answer_document(
                BufferedInputFile(out.data, filename=out.filename or "capture.txt"),
                caption=caption_html(card),
                parse_mode="HTML",
            )
            return True
        if out.text:
            url = out.text.rsplit("\n", 1)[-1].strip()
            result = await adeliver(
                message.bot.token, message.chat.id,
                "<p><b>{check} Published to Telegraph</b></p>"
                f'<p><a href="{escape(url)}">Open the Telegraph page</a></p>',
            )
            return bool(result.get("ok"))
    except Exception:
        log.exception("Formatter output failed for %s", key)
        await _error(message, f"Couldn’t export {label}")
    return False
