"""Verified custom-emoji palette tables and bot-to-theme mappings for tg-kit.

All custom_emoji_id values are sourced from `tg_kit/icons.json` (lpmicons) and
`~/calm/skills/library/ecosystem/telegram-emoji/catalog.json` (FragmentIcons,
IconsBlueEmoji, itmm_emoji, MateriumEmoji, TopicIcons, vector_icons_by_fStikBot).
"""
from __future__ import annotations

BRIGHT_STYLES: frozenset[str] = frozenset({"primary", "success", "danger"})

# White-on-color badges in lpmicons whose inner glyph color matches each Telegram button style.
STYLE_ON_COLOR: dict[str, frozenset[str]] = {
    "primary": frozenset({"spark", "phone", "rocket", "tier2"}),
    "success": frozenset({"check", "play", "browser", "wand", "tier3"}),
    "danger": frozenset({"cross", "stop", "card", "tier4"}),
}

# Adaptive (needs_repainting=True) monochrome silhouettes from TopicIcons / vector_icons_by_fStikBot.
MONO_ICONS: dict[str, tuple[str, str]] = {
    "bell": ("5361643005444899140", "🔔"),
    "bolt": ("5348235470461483629", "⚡"),
    "book": ("5346132860631791153", "📖"),
    "bulb": ("5364338672948754505", "💡"),
    "calendar": ("5364233403300330811", "📅"),
    "camera": ("5348104929225489792", "📷"),
    "chart": ("5350723128404228854", "📈"),
    "chat": ("5323538339062628165", "💬"),
    "clip": ("5454419255430767770", "📎"),
    "clock": ("5350438526691326210", "⏱"),
    "doc": ("5361740436778009413", "📄"),
    "edit": ("5361905569680605959", "✏"),
    "eye": ("5350753893254968514", "👁"),
    "fire": ("5345941618623005800", "🔥"),
    "folder": ("5345987742276797245", "📁"),
    "gear": ("5348239232852836489", "⚙"),
    "globe": ("5350469811233110106", "🌐"),
    "lock": ("5348223165380179822", "🔒"),
    "mic": ("5348138640423793920", "🎙"),
    "question": ("5348337458754894202", "❓"),
    "rocket": ("5361930420361378687", "🚀"),
    "search": ("5348544647977254780", "🔍"),
    "star": ("5348409781709192562", "⭐"),
    "warn": ("5345814569195421891", "⚠"),
}

MONO_BUTTON_ICONS: dict[str, str] = {k: v[0] for k, v in MONO_ICONS.items()}

FRAGMENT_SKY: dict[str, tuple[str, str]] = {
    "bell": ("5330513091073427682", "🔔"),
    "bolt": ("5328041874265494026", "⚡"),
    "box": ("5330211949441470299", "📦"),
    "chat": ("5330289087054103251", "💬"),
    "check": ("5330466473498398287", "✅"),
    "cross": ("5330092914422857080", "❌"),
    "doc": ("5330446604979686027", "📄"),
    "folder": ("5330292806495783427", "📁"),
    "grid": ("5330434162459430981", "☰"),
    "info": ("5327779662217106702", "ℹ"),
    "play": ("5330521792677167927", "▶"),
    "question": ("5330477258161275460", "❓"),
    "rec": ("5330521792677167927", "▶"),
    "search": ("5328219406738673755", "🔍"),
    "spark": ("5328041874265494026", "✨"),
    "star": ("5330332595072813440", "⭐"),
    "warn": ("5330233492997426346", "⚠"),
}

ICONS_BLUE: dict[str, tuple[str, str]] = {
    "bell": ("4967778303785042605", "🔔"),
    "bolt": ("4969929000068580053", "⚡"),
    "bulb": ("4968003407315993509", "💡"),
    "camera": ("4967683153079566981", "📷"),
    "chart": ("4967970726909838084", "📊"),
    "check": ("4967612238874542985", "✅"),
    "clock": ("4967710224258433643", "⏱"),
    "cross": ("4970239229851337393", "❌"),
    "doc": ("4967625145251267473", "📄"),
    "folder": ("4967570599166608213", "📁"),
    "gear": ("4967490064234840998", "⚙"),
    "globe": ("4967844098389050235", "🌐"),
    "info": ("4970095936857440997", "ℹ"),
    "link": ("4967826519087907994", "🔗"),
    "lock": ("4970224115861422958", "🔒"),
    "mail": ("4967770306555937780", "✉"),
    "mic": ("4967500827422884651", "🎙"),
    "phone": ("4967544992571589785", "☎"),
    "pin": ("4970003148383978212", "📌"),
    "play": ("4969955006095557136", "▶"),
    "question": ("4967611285391803206", "❓"),
    "retry": ("4967545731305964397", "🔄"),
    "spark": ("4970033831630341184", "✨"),
    "warn": ("4967800109334004515", "⚠"),
}

ITMM_CYAN: dict[str, tuple[str, str]] = {
    "bolt": ("5438539112070002676", "⚡"),
    "bulb": ("5438237218818765048", "💡"),
    "chat": ("5438246259724925761", "💬"),
    "check": ("5436374843689808611", "✅"),
    "eye": ("5440374141142186346", "👁"),
    "fire": ("5438624667818539113", "🔥"),
    "pin": ("5436048220016881696", "📌"),
    "question": ("5436095507606811633", "❓"),
    "spark": ("5433698104106828035", "✨"),
    "star": ("5438354209432941042", "⭐"),
    "warn": ("5436327594754586452", "⚠"),
}

MATERIUM_SLATE: dict[str, tuple[str, str]] = {
    "bulb": ("6260423559911310997", "💡"),
    "camera": ("6066879294032840715", "📷"),
    "chart": ("6062298526728062865", "📈"),
    "chat": ("6062271266570634910", "💬"),
    "check": ("6307344346748290621", "✅"),
    "clock": ("6318634424200072807", "⏱"),
    "cross": ("6305529250619328282", "❌"),
    "doc": ("6080393777996891841", "📄"),
    "eye": ("6066413350210766968", "👁"),
    "fire": ("6318834840259006440", "🔥"),
    "folder": ("6064226378633446916", "📁"),
    "gear": ("6316474721370115520", "⚙"),
    "globe": ("6325764327609469941", "🌐"),
    "info": ("6064535624868693898", "ℹ"),
    "link": ("6064574365473703930", "🔗"),
    "play": ("6080218427367098105", "▶"),
    "question": ("6307522523466565454", "❓"),
    "rocket": ("6318626044718877760", "🚀"),
    "search": ("6062280427735877962", "🔍"),
    "wand": ("6293977751393143615", "✨"),
    "warn": ("6307702405286856447", "⚠"),
}

# Future unlisted bots hash strictly within calm non-green themes (never accidental green).
NON_GREEN_POOL: tuple[str, ...] = ("sky", "cobalt", "cyan", "slate", "mono", "plum", "amber")
DEFAULT_THEME = "cobalt"

# Explicit bot_id / @username / project slug -> theme name.
BOT_THEMES: dict[str, str] = {
    # Ocean Sky: Zoom / Video calls
    "9210243423": "sky",
    "calmmage_zoom_bot": "sky",
    "p-zoom-bot": "sky",
    # Royal Cobalt: Personal Assistant / Orchestration
    "8908260007": "cobalt",
    "calmmage_agent_bot": "cobalt",
    "7138173693": "cobalt",
    "calmmage_task_tracker_bot": "cobalt",
    "p-personal-assistant": "cobalt",
    "8869551366": "cobalt",
    "calmmage_orca_chats_bot": "cobalt",
    "7844267951": "cobalt",
    "calmmage_bot": "cobalt",
    # Nordic Cyan: Family / Home / Health / Kids / Travel
    "8822807496": "cyan",
    "calmmage_family_mgr_bot": "cyan",
    "8963608894": "cyan",
    "calmmage_home_mgr_bot": "cyan",
    "8874637019": "cyan",
    "calmmage_parenting_bot": "cyan",
    "8866331634": "cyan",
    "calmmage_health_mgr_bot": "cyan",
    "9250732073": "cyan",
    "calmmage_food_mgr_bot": "cyan",
    "8854910999": "cyan",
    "calmmage_travel_mgr_bot": "cyan",
    # Calm Emerald: Task completion / Backlog / Review / Sorting (the only green-CTA group)
    "9071819562": "emerald",
    "calmmage_backlog_bot": "emerald",
    "9110166155": "emerald",
    "calm_sorting_bot": "emerald",
    "outstanding_items_bot": "emerald",
    "p-review-bot": "emerald",
    "8913237850": "emerald",
    "calmmage_save_as_bot": "emerald",
    # Adaptive Mono: Quiet editorial Feeds / Digest / News / Tips
    "9157359773": "mono",
    "calmmage_feeds_bot": "mono",
    "8260161511": "mono",
    "calmmage_service_05_bot": "mono",
    "p-digest": "mono",
    "8666927517": "mono",
    "calmmage_news_bot": "mono",
    "lavrov_tips_bot": "mono",
    # Cool Slate: Archivist / Whisper / Infrastructure / CRM
    "6060176273": "slate",
    "calmmage_archivist_bot": "slate",
    "8590034414": "slate",
    "calmmage_channel_manager_bot": "slate",
    "8638383345": "slate",
    "calmmage_subscriptions_mgr_bot": "slate",
    "9197151597": "slate",
    "calmmage_repair_log_bot": "slate",
    "calmmage_whisper_bot": "slate",
    "p-whisper-bot": "slate",
    "9275258770": "slate",
    "calmmage_assistance_crm_bot": "slate",
    # Studio Plum: Vibecode / Art / Studio / Ideas / Skills
    "9166230825": "plum",
    "calmmage_vibecode_bot": "plum",
    "8927314897": "plum",
    "calmmage_art_review_bot": "plum",
    "9267678273": "plum",
    "greg_lavrov_studio_bot": "plum",
    "9058651314": "plum",
    "calmmage_idea_builder_bot": "plum",
    "8432710788": "plum",
    "calmmage_idea_surfacer_bot": "plum",
    "lavrov_picture_bot": "plum",
    "lavrov_skills_bot": "plum",
    # Warm Amber: Club 146 / Community / Channels / Goodies
    "8217746816": "amber",
    "lavrov_channel_bot": "amber",
    "8946467895": "amber",
    "club146_staging_bot": "amber",
    "8881217975": "amber",
    "club146_ops_alerts_bot": "amber",
    "7604973961": "amber",
    "register_146_meetup_test_bot": "amber",
    "club146bot": "amber",
    "club_146_ai_bot": "amber",
    "calmmage_goodies_bot": "amber",
}
