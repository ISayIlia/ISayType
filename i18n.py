"""
Lightweight RU / EN localization for ISayType.
Auto-detects Windows UI language when set to "auto".
"""
import ctypes

APP_NAME = "ISayType"
APP_VERSION = "2.2.1"

_current_lang = "ru"


def detect_system_language() -> str:
    try:
        lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF
        # 0x19 = Russian, 0x22 = Ukrainian, 0x23 = Belarusian, 0x3F = Kazakh
        if lang_id in (0x19, 0x22, 0x23, 0x3F):
            return "ru"
        return "en"
    except Exception:
        return "en"


def set_ui_language(pref: str) -> str:
    global _current_lang
    p = (pref or "auto").strip().lower()
    if p in ("ru", "en"):
        _current_lang = p
    else:
        _current_lang = detect_system_language()
    return _current_lang


def get_ui_language() -> str:
    return _current_lang


STRINGS = {
    # Window & 5 clean tabs
    "settings_title": {"ru": "ISayType — Настройки", "en": "ISayType — Settings"},
    "tab_dictation": {"ru": "Диктовка", "en": "Dictation"},
    "tab_keys": {"ru": "Клавиши", "en": "Keys & Layout"},
    "tab_sound": {"ru": "Звук", "en": "Sound"},
    "tab_appearance": {"ru": "Вид", "en": "Appearance"},
    "tab_about": {"ru": "Инфо", "en": "About"},

    # Footer buttons
    "btn_reset_pos": {"ru": "Сбросить позицию", "en": "Reset position"},
    "btn_save": {"ru": "Сохранить", "en": "Save"},

    # Tray & context menu
    "menu_settings": {"ru": "Настройки", "en": "Settings"},
    "menu_reset_pos": {"ru": "Сбросить позицию виджета", "en": "Reset widget position"},
    "menu_hide_widget": {"ru": "Скрыть виджет", "en": "Hide widget"},
    "menu_show_widget": {"ru": "Показать виджет", "en": "Show widget"},
    "menu_exit": {"ru": "Выход", "en": "Exit"},

    # Widget states
    "widget_dictation": {"ru": "Диктовка", "en": "Dictate"},
    "widget_processing": {"ru": "Распознавание...", "en": "Transcribing..."},
    "widget_done": {"ru": "Готово", "en": "Done"},
    "widget_no_signal": {"ru": "Нет сигнала", "en": "No mic signal"},
    "widget_loading": {"ru": "Загрузка ИИ...", "en": "Loading AI..."},
    "widget_downloading": {"ru": "Загрузка модели...", "en": "Downloading model..."},
    "widget_error": {"ru": "Ошибка ИИ", "en": "AI error"},

    # Tab 1: Dictation
    "card_speech": {"ru": "Распознавание речи", "en": "Speech Recognition"},
    "lbl_dictation_lang": {"ru": "Язык диктовки:", "en": "Dictation language:"},
    "lbl_typing_mode": {"ru": "Вставка текста:", "en": "Text insertion:"},
    "typing_paste": {"ru": "Буфер (Ctrl+V)", "en": "Clipboard (Ctrl+V)"},
    "typing_unicode": {"ru": "Посимвольно (Unicode)", "en": "Keystrokes (Unicode)"},
    "chk_clean_disf": {"ru": "Убирать запинки и повторы", "en": "Remove stutters & repeats"},
    "chk_restore_clip": {"ru": "Сохранять содержимое буфера обмена", "en": "Preserve clipboard contents"},
    "lbl_vocab": {"ru": "Подсказки для диктовки:", "en": "Dictation hints:"},

    "card_hw": {"ru": "Микрофон и модель ИИ", "en": "Microphone & AI Model"},
    "lbl_mic": {"ru": "Микрофон:", "en": "Microphone:"},
    "mic_default": {"ru": "По умолчанию (системный)", "en": "System default"},
    "lbl_model": {"ru": "Модель ИИ:", "en": "AI model:"},
    "lbl_compute": {"ru": "Устройство:", "en": "Compute device:"},
    "compute_cpu": {"ru": "Процессор (CPU)", "en": "Processor (CPU)"},
    "compute_cuda": {"ru": "Видеокарта (CUDA)", "en": "GPU (NVIDIA CUDA)"},
    "btn_download_model": {"ru": "Скачать", "en": "Download"},
    "btn_install_cuda": {"ru": "Установить CUDA", "en": "Install CUDA"},
    "cuda_installed": {"ru": "CUDA готова", "en": "CUDA ready"},
    "cuda_missing": {"ru": "CUDA не установлена", "en": "CUDA not installed"},
    "model_ready": {"ru": "Скачана", "en": "Ready"},
    "model_missing": {"ru": "Не скачана", "en": "Not downloaded"},
    "lbl_active_status": {"ru": "Активно: {status}", "en": "Active: {status}"},
    "status_not_loaded": {"ru": "Загрузка...", "en": "Loading..."},
    "model_tinyasr": {"ru": "Мгновенная (TinyASR)", "en": "Instant (TinyASR)"},
    "model_fast": {"ru": "Скорость (small)", "en": "Fast (small)"},
    "model_balanced": {"ru": "Баланс (medium)", "en": "Balanced (medium)"},
    "model_quality": {"ru": "Качество (turbo)", "en": "Best quality (turbo)"},
    "model_recommended_tag": {"ru": " ★", "en": " ★"},
    "lbl_model_rec_hint": {"ru": "По умолчанию: {rec}", "en": "Default: {rec}"},
    "lbl_model_rec_hint_gpu": {"ru": "По умолчанию: {rec} · Для NVIDIA CUDA также подойдёт {whisper_rec}", "en": "Default: {rec} · For NVIDIA CUDA, {whisper_rec} also fits well"},
    "model_tooltip": {
        "ru": (
            "Мгновенная (TinyASR, ~35 МБ) — выбрана по умолчанию:\n"
            "печатает слова в реальном времени прямо во время речи,\n"
            "мгновенно работает на любом ПК и ноутбуке без видеокарты.\n\n"
            "Модели Whisper (обработка после нажатия стоп):\n"
            "• Скорость (small) — для обычных процессоров (CPU)\n"
            "• Баланс (medium) — для мощных процессоров (16+ потоков)\n"
            "• Качество (turbo) — максимум точности для видеокарт NVIDIA (CUDA)"
        ),
        "en": (
            "Instant (TinyASR, ~35 MB) — default:\n"
            "streams words live as you speak, runs instantly\n"
            "on any PC or laptop without a GPU.\n\n"
            "Whisper models (transcribe after stopping):\n"
            "• Fast (small) — for standard CPUs\n"
            "• Balanced (medium) — for high-core CPUs (16+ threads)\n"
            "• Best quality (turbo) — highest accuracy for NVIDIA CUDA GPUs"
        ),
    },
    "model_downloading_msg": {"ru": "Загрузка модели {model}...", "en": "Downloading {model}..."},

    # Tab 2: Keys, Layout & Clipboard
    "card_all_hotkeys": {"ru": "Горячие клавиши", "en": "Hotkeys"},
    "lbl_hotkey": {"ru": "Запись голоса:", "en": "Voice recording:"},
    "lbl_hide_hotkey": {"ru": "Показать / скрыть виджет:", "en": "Show / hide widget:"},
    "lbl_clip_hotkey": {"ru": "История буфера обмена:", "en": "Clipboard history:"},
    "hk_word": {"ru": "Слово / выделение (смена раскладки):", "en": "Word / selection (switch layout):"},
    "hk_noswitch": {"ru": "Слово / выделение (без смены):", "en": "Word / selection (keep layout):"},
    "hk_case": {"ru": "Смена регистра (ааа → ААА → Ааа):", "en": "Cycle case (aaa → AAA → Aaa):"},
    "hk_press": {"ru": "Нажмите клавиши…", "en": "Press keys…"},
    "hk_off": {"ru": "Выкл", "en": "Off"},

    "card_sw_main": {"ru": "Автопереключатель раскладки", "en": "Layout Switcher"},
    "chk_sw_enabled": {"ru": "Включить смену раскладки", "en": "Enable layout switcher"},
    "chk_sw_auto": {"ru": "Автоисправление раскладки", "en": "Auto-correct wrong layout"},
    "chk_sw_live": {"ru": "Переключать на лету (во время набора)", "en": "Live switch while typing"},
    "chk_sw_edu": {"ru": "Автообучение и автоисключение (×2)", "en": "Auto-learn & auto-exclude (×2)"},
    "lbl_excl_apps": {"ru": "Исключённые программы:", "en": "Excluded apps:"},
    "lbl_excl_words": {"ru": "Не переводить слова:", "en": "Do not switch words:"},
    "lbl_dict_stats": {"ru": "Обучено: {edu} · Исключено: {excl}", "en": "Learned: {edu} · Excluded: {excl}"},
    "btn_open_dict": {"ru": "Словарь", "en": "Dictionary"},
    "btn_reset_dict": {"ru": "Сбросить", "en": "Reset"},

    "card_clipboard": {"ru": "История буфера обмена (5 записей)", "en": "Clipboard History (5 items)"},
    "chk_clip_enabled": {"ru": "Включить историю буфера обмена", "en": "Enable clipboard history"},
    "chk_clip_after_paste": {"ru": "Показывать мини-окно после вставки", "en": "Show mini-picker after paste"},
    "chk_clip_ignore_pwd": {"ru": "Игнорировать все поля паролей", "en": "Ignore all password fields"},
    "lbl_clip_timeout": {"ru": "Автоочистка при простое:", "en": "Auto-clear on idle:"},
    "clip_timeout_off": {"ru": "Откл", "en": "Off"},
    "clip_popup_title": {"ru": "Буфер обмена", "en": "Clipboard"},

    # Tab 3: Sound (Bencho tactile cues)
    "card_sound_main": {"ru": "Звуковые сигналы", "en": "Sound Feedback"},
    "chk_sound_master": {"ru": "Включить фоновые звуки", "en": "Enable background sounds"},
    "lbl_sound_volume": {"ru": "Громкость:", "en": "Volume:"},
    "card_sound_events": {"ru": "События", "en": "Events"},
    "chk_snd_dictation": {"ru": "Старт и стоп записи (perk / hush)", "en": "Record start & stop (perk / hush)"},
    "chk_snd_switcher": {"ru": "Автоисправление раскладки (glint)", "en": "Layout auto-switch (glint)"},
    "chk_snd_clipboard": {"ru": "Окно буфера и вставка (wisp / plop)", "en": "Clipboard popup & paste (wisp / plop)"},

    # Tab 4: Appearance & System
    "card_system": {"ru": "Система и интерфейс", "en": "System & Interface"},
    "lbl_ui_lang": {"ru": "Язык интерфейса:", "en": "Interface language:"},
    "chk_autostart": {"ru": "Запускать при входе в Windows", "en": "Start with Windows"},
    "chk_always_show": {"ru": "Показывать виджет постоянно", "en": "Always show widget"},
    "card_theme_style": {"ru": "Тема и прозрачность", "en": "Theme & Opacity"},
    "lbl_theme": {"ru": "Тема:", "en": "Theme:"},
    "lbl_opacity": {"ru": "Прозрачность:", "en": "Opacity:"},
    "card_colors": {"ru": "Цвета темы", "en": "Theme Colors"},
    "btn_reset_colors": {"ru": "↺ Сбросить цвета темы", "en": "↺ Reset theme colors"},
    "color_auto": {"ru": "авто", "en": "auto"},

    # Theme display names
    "theme_dark": {"ru": "Тёмная", "en": "Dark"},
    "theme_silver": {"ru": "Серебристая", "en": "Silver"},
    "theme_cyber_amber": {"ru": "Cyber Amber", "en": "Cyber Amber"},
    "theme_liquid_glass": {"ru": "Liquid Glass", "en": "Liquid Glass"},
    "theme_metal": {"ru": "Metal (Золото)", "en": "Metal (Gold)"},

    # Theme color role labels
    "role_widget": {"ru": "Цвет фона виджета", "en": "Widget background"},
    "role_widget_metal": {"ru": "Оттенок слитка", "en": "Metal bar tint"},
    "role_widget_glass_dark": {"ru": "Оттенок стекла на тёмном фоне", "en": "Glass tint (dark bg)"},
    "role_widget_glass_light": {"ru": "Оттенок стекла на светлом фоне", "en": "Glass tint (light bg)"},
    "role_accent": {"ru": "Акцент (индикация звука и точка готовности)", "en": "Accent (audio level & ready dot)"},
    "role_accent_glass": {"ru": "Блик и контур стекла", "en": "Glass rim & highlight"},
    "role_text_dark_bg": {"ru": "Цвет текста на тёмном фоне", "en": "Text color (dark bg)"},
    "role_text_light_bg": {"ru": "Цвет текста на светлом фоне", "en": "Text color (light bg)"},
    "role_text_main": {"ru": "Цвет текста", "en": "Text color"},
    "role_mic_head": {"ru": "Цвет головки микрофона", "en": "Mic capsule color"},
    "role_mic_body": {"ru": "Цвет корпуса микрофона", "en": "Mic body color"},
    "role_keycap_border": {"ru": "Обводка кнопки F8", "en": "F8 keycap border"},
    "role_border_grip": {"ru": "Обводка виджета и точки перемещения", "en": "Widget border & drag grip"},

    # Text entry right-click context menu & tag-list inputs
    "ctx_cut": {"ru": "Вырезать", "en": "Cut"},
    "ctx_copy": {"ru": "Копировать", "en": "Copy"},
    "ctx_paste": {"ru": "Вставить", "en": "Paste"},
    "ctx_select_all": {"ru": "Выделить всё", "en": "Select All"},
    "ph_words_comma": {"ru": "Через запятую → Enter", "en": "Comma-separated → Enter"},
    "tip_edit_list": {"ru": "Открыть и редактировать список слов", "en": "Open & edit word list"},
    "wordlist_header_vocab": {
        "ru": "# ISayType — Подсказки для диктовки (по одному слову или термину на строку)",
        "en": "# ISayType — Dictation hints (one word or term per line)",
    },
    "wordlist_header_excl": {
        "ru": "# ISayType — Слова-исключения для раскладки (по одному слову на строку)",
        "en": "# ISayType — Excluded words for layout switcher (one word per line)",
    },

    # Tab 5: About & Diagnostics (Variant B)
    "card_about": {"ru": "О программе", "en": "About"},
    "about_heading": {"ru": "Спасибо за использование ISayType!", "en": "Thanks for using ISayType!"},
    "about_body": {
        "ru": "Программа полностью бесплатна. Если она экономит вам время — можно поддержать автора и выход обновлений.",
        "en": "ISayType is 100% free. If it saves you time, you can support the author and future updates."
    },
    "about_site_lbl": {"ru": "Сайт:", "en": "Website:"},
    "about_support_lbl": {"ru": "Поддержать:", "en": "Support:"},
    "about_contact_lbl": {"ru": "Связаться с автором:", "en": "Contact author:"},
    "about_version": {"ru": "Версия {ver}", "en": "Version {ver}"},
    "card_diag": {"ru": "Обновления и диагностика", "en": "Updates & Diagnostics"},
    "btn_check_updates": {"ru": "Проверить обновления", "en": "Check for updates"},
    "btn_install_update": {"ru": "Обновить до v{ver}", "en": "Update to v{ver}"},
    "upd_checking": {"ru": "Проверка...", "en": "Checking..."},
    "upd_up_to_date": {"ru": "Установлена последняя версия", "en": "You are up to date"},
    "upd_available": {"ru": "Доступна версия v{ver}", "en": "Version v{ver} is available"},
    "upd_error": {"ru": "Не удалось проверить обновления", "en": "Could not check for updates"},
    "btn_open_logs": {"ru": "Открыть логи", "en": "Open logs"},
    "btn_send_bug": {"ru": "Сообщить об ошибке", "en": "Report a bug"},
}


def tr(key: str, **kwargs) -> str:
    entry = STRINGS.get(key)
    if not entry:
        return key
    text = entry.get(_current_lang) or entry.get("en") or key
    if kwargs:
        try:
            return text.format(**kwargs)
        except Exception:
            return text
    return text
