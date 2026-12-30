import ctypes
from ctypes import wintypes
import threading
import queue
import time
import os
import json
import pyperclip
from app_logger import get_logger
from system_integrations import (
    INPUT,
    INPUT_KEYBOARD,
    KEYEVENTF_UNICODE,
    KEYEVENTF_KEYUP,
    get_process_name_by_hwnd,
    play_audio_cue,
)

logger = get_logger("switcher")

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE

WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
WM_LBUTTONDOWN = 0x0201
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_QUIT = 0x0012
WM_INPUTLANGCHANGEREQUEST = 0x0050
LLKHF_INJECTED = 0x00000010

# Signature tag on our own SendInput events so the hook ignores them
SYNTHETIC_EXTRA_INFO = 0x57485357

VK_BACK = 0x08
VK_TAB = 0x09
VK_RETURN = 0x0D
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_PAUSE = 0x13
VK_CAPITAL = 0x14
VK_ESCAPE = 0x1B
VK_SPACE = 0x20
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_LMENU = 0xA4
VK_RMENU = 0xA5
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_SCROLL = 0x91

RESET_VKS = {
    VK_RETURN, VK_TAB, VK_ESCAPE,
    0x21, 0x22, 0x23, 0x24,  # PgUp, PgDn, End, Home
    0x25, 0x26, 0x27, 0x28,  # Arrow keys
    0x2E,  # Delete
}

TRIGGER_CHARS = {" ", ".", ",", "!", "?", ";", ":"}

PRIMARY_LANG_MAP = {
    0x09: ("en", "English (EN)"),
    0x19: ("ru", "Русский (RU)"),
    0x22: ("uk", "Українська (UK)"),
    0x23: ("be", "Беларуская (BE)"),
    0x3F: ("kk", "Қазақша (KK)"),
    0x02: ("bg", "Български (BG)"),
    0x1A: ("sr", "Српски (SR)"),
    0x07: ("de", "Deutsch (DE)"),
    0x0C: ("fr", "Français (FR)"),
    0x0A: ("es", "Español (ES)"),
    0x10: ("it", "Italiano (IT)"),
    0x16: ("pt", "Português (PT)"),
    0x15: ("pl", "Polski (PL)"),
    0x05: ("cs", "Čeština (CS)"),
    0x1B: ("sk", "Slovenčina (SK)"),
    0x1F: ("tr", "Türkçe (TR)"),
    0x13: ("nl", "Nederlands (NL)"),
    0x1D: ("sv", "Svenska (SV)"),
    0x14: ("no", "Norsk (NO)"),
    0x06: ("da", "Dansk (DA)"),
    0x0B: ("fi", "Suomi (FI)"),
    0x0E: ("hu", "Magyar (HU)"),
    0x18: ("ro", "Română (RO)"),
    0x08: ("el", "Ελληνικά (EL)"),
    0x0D: ("he", "עברית (HE)"),
    0x01: ("ar", "العربية (AR)"),
}

CYRILLIC_LANGS = {"ru", "uk", "be", "kk", "bg", "sr"}
LATIN_LANGS = {"en", "de", "fr", "es", "it", "pt", "pl", "cs", "sk", "tr", "nl", "sv", "no", "da", "fi", "hu", "ro"}

# Fallback RU <-> EN physical key mapping
EN_CHARS = "`qwertyuiop[]asdfghjkl;'zxcvbnm,./~QWERTYUIOP{}ASDFGHJKL:\"ZXCVBNM<>?"
RU_CHARS = "ёйцукенгшщзхъфывапролджэячсмитьбю.ЁЙЦУКЕНГШЩЗХЪФЫВАПРОЛДЖЭЯЧСМИТЬБЮ,"
EN_TO_RU = str.maketrans(EN_CHARS, RU_CHARS)
RU_TO_EN = str.maketrans(RU_CHARS, EN_CHARS)

# Compact high-frequency short words for multi-language auto-detection
LANG_COMMON_WORDS = {
    "ru": {
        "и", "в", "во", "не", "что", "он", "на", "я", "с", "со", "как", "а", "то", "все", "всё",
        "она", "так", "его", "но", "да", "ты", "к", "у", "же", "вы", "за", "бы", "по", "только",
        "её", "ее", "мне", "было", "вот", "от", "меня", "ещё", "еще", "нет", "о", "из", "ему",
        "теперь", "когда", "даже", "ну", "вдруг", "ли", "если", "уже", "или", "ни", "быть", "был",
        "него", "до", "вас", "нибудь", "опять", "уж", "вам", "ведь", "там", "потом", "себя", "ничего",
        "привет", "пока", "спасибо", "хорошо", "ладно", "может", "нужно", "надо", "очень", "просто",
        "сейчас", "сегодня", "завтра", "вчера", "здесь", "тут", "где", "почему", "зачем", "кто",
        "можно", "нельзя", "давай", "дела", "день", "время", "работа", "дом", "человек", "слово",
    },
    "en": {
        "the", "be", "to", "of", "and", "a", "in", "that", "have", "i", "it", "for", "not", "on",
        "with", "he", "as", "you", "do", "at", "this", "but", "his", "by", "from", "they", "we",
        "say", "her", "she", "or", "an", "will", "my", "one", "all", "would", "there", "their",
        "what", "so", "up", "out", "if", "about", "who", "get", "which", "go", "me", "when",
        "make", "can", "like", "time", "no", "just", "him", "know", "take", "into", "year", "your",
        "good", "some", "could", "them", "see", "other", "than", "then", "now", "look", "only",
        "come", "its", "over", "think", "also", "back", "after", "use", "two", "how", "our", "work",
        "hello", "hi", "yes", "ok", "okay", "thanks", "please", "sorry", "test", "code", "file",
        "print", "import", "return", "def", "class", "true", "false", "none", "null", "var", "let",
        "const", "http", "https", "google", "youtube", "windows", "python", "github", "telegram",
    },
    "uk": {
        "і", "в", "у", "не", "що", "на", "я", "з", "як", "та", "до", "це", "він", "вона", "вони",
        "але", "так", "ні", "привіт", "дякую", "добре", "зараз", "тут", "там", "де", "коли",
        "мене", "тебе", "його", "її", "ми", "ви", "буде", "був", "була", "можна", "треба", "дуже",
        "тільки", "ще", "вже", "або", "якщо", "тому", "хто", "чому", "сьогодні", "завтра", "слово",
    },
    "be": {
        "і", "ў", "у", "не", "што", "на", "я", "з", "як", "ды", "да", "гэта", "ён", "яна", "яны",
        "але", "так", "не", "прывітанне", "дзякуй", "добра", "зараз", "тут", "там", "дзе", "калі",
        "мяне", "цябе", "яго", "яе", "мы", "вы", "будзе", "быў", "была", "можна", "трэба", "вельмі",
    },
    "kk": {
        "және", "мен", "сен", "ол", "біз", "сіз", "бұл", "сол", "үшін", "туралы", "бар", "жоқ",
        "иә", "сәлем", "рахмет", "жақсы", "қазір", "мұнда", "онда", "қайда", "қашан", "неге",
        "болады", "керек", "өте", "тек", "бүгін", "ертең", "күн", "уақыт", "жұмыс", "адам",
    },
    "bg": {
        "и", "в", "на", "не", "че", "за", "с", "да", "се", "от", "по", "той", "тя", "те", "аз",
        "ти", "ние", "вие", "това", "как", "но", "или", "ако", "още", "вече", "само", "много",
        "здравей", "благодаря", "добре", "сега", "тук", "там", "къде", "кога", "защо", "може",
    },
    "de": {
        "der", "die", "das", "und", "in", "zu", "den", "von", "mit", "ist", "ich", "nicht", "ein",
        "eine", "auf", "für", "auch", "es", "an", "werden", "aus", "er", "hat", "dass", "sie", "hallo", "danke",
        "aber", "oder", "wie", "was", "wir", "ihr", "haben", "sein", "kann", "bitte", "gut", "sehr",
        "über", "unter", "schon", "jetzt", "hier", "dort", "wenn", "weil", "mehr", "immer", "noch", "heute",
        "morgen", "zeit", "arbeit", "machen", "gehen", "sehen", "wissen", "können", "müssen", "wollen",
    },
    "fr": {
        "le", "la", "les", "de", "des", "un", "une", "et", "est", "en", "que", "qui", "dans", "pour",
        "pas", "sur", "ce", "il", "elle", "nous", "vous", "avec", "tout", "mais", "bonjour", "merci",
        "oui", "non", "très", "bien", "aussi", "comme", "être", "avoir", "faire", "plus", "ici",
        "où", "quand", "pourquoi", "comment", "cette", "sont", "été", "peut", "faut", "toujours",
        "maintenant", "demain", "temps", "travail", "dire", "voir", "savoir", "vouloir", "sans",
    },
    "es": {
        "el", "la", "los", "las", "de", "del", "que", "y", "en", "un", "una", "es", "por", "con",
        "no", "para", "como", "pero", "más", "este", "hola", "gracias", "bien",
        "sí", "muy", "todo", "esta", "eso", "aqui", "aquí", "donde", "cuando", "porque", "bueno",
        "también", "ahora", "hoy", "mañana", "tiempo", "trabajo", "hacer", "puede", "quiero", "tengo",
        "estoy", "son", "hay", "sin", "sobre", "entre", "hasta", "desde", "siempre", "nunca",
    },
    "it": {
        "il", "lo", "la", "i", "gli", "le", "di", "del", "che", "e", "in", "un", "una", "è", "per",
        "con", "non", "su", "come", "ma", "più", "questo", "questa", "ciao", "grazie", "bene",
        "sì", "molto", "tutto", "qui", "dove", "quando", "perché", "anche", "ora", "oggi", "domani",
        "sono", "fare", "può", "essere", "avere", "sempre", "tempo", "lavoro", "senza", "dopo",
    },
    "pt": {
        "o", "a", "os", "as", "de", "do", "da", "que", "e", "em", "um", "uma", "é", "por", "com",
        "não", "para", "como", "mas", "mais", "este", "esta", "olá", "obrigado", "bem", "sim",
        "muito", "tudo", "aqui", "onde", "quando", "porque", "também", "agora", "hoje", "amanhã",
        "são", "fazer", "pode", "ter", "ser", "sempre", "tempo", "trabalho", "sem", "depois",
    },
    "pl": {
        "i", "w", "na", "nie", "z", "do", "to", "że", "się", "o", "jest", "jak", "ale", "co", "za",
        "od", "po", "czy", "tak", "cześć", "dzięki", "dobrze", "teraz", "tutaj", "tam", "gdzie",
        "kiedy", "dlaczego", "bardzo", "tylko", "już", "jeszcze", "można", "trzeba", "będzie",
        "wszystko", "dzisiaj", "jutro", "czas", "praca", "proszę", "dziękuję",
    },
    "cs": {
        "a", "v", "na", "je", "se", "to", "že", "z", "do", "s", "o", "ne", "jak", "ale", "co",
        "za", "od", "po", "pro", "ano", "ahoj", "děkuji", "dobře", "teď", "tady", "tam", "kde",
        "kdy", "proč", "velmi", "jen", "už", "ještě", "může", "bude", "všechno", "dnes", "zítra",
    },
    "tr": {
        "ve", "bir", "bu", "da", "de", "için", "ile", "ne", "var", "yok", "ama", "çok", "daha",
        "en", "gibi", "kadar", "sonra", "önce", "ben", "sen", "biz", "siz", "merhaba", "teşekkürler",
        "evet", "hayır", "iyi", "şimdi", "burada", "nerede", "nasıl", "neden", "her", "zaman",
    },
    "nl": {
        "de", "het", "een", "en", "van", "in", "op", "is", "dat", "te", "voor", "met", "niet",
        "zijn", "als", "maar", "ook", "aan", "om", "dan", "nog", "wel", "hallo", "bedankt", "goed",
        "ja", "nee", "zeer", "hier", "daar", "waar", "wanneer", "waarom", "nu", "vandaag", "morgen",
    },
    "el": {
        "και", "το", "να", "σε", "με", "για", "που", "είναι", "δεν", "από", "την", "του", "της",
        "στο", "στη", "θα", "ότι", "αλλά", "ναι", "όχι", "γεια", "ευχαριστώ", "καλά", "τώρα", "εδώ",
    },
    "he": {
        "של", "את", "לא", "על", "זה", "הוא", "היא", "אני", "אתה", "עם", "כי", "אם", "גם", "אבל",
        "כן", "שלום", "תודה", "טוב", "עכשיו", "כאן", "איפה", "מתי", "למה", "מה", "מי", "כל",
    },
    "ar": {
        "في", "من", "على", "إلى", "أن", "هذا", "هذه", "هو", "هي", "أنا", "مع", "عن", "لا", "نعم",
        "مرحبا", "شكرا", "جيد", "الآن", "هنا", "أين", "متى", "لماذا", "ماذا", "كل", "لكن", "أو",
    },
}

LANG_BIGRAMS = {
    "ru": {
        "ст", "но", "то", "на", "ен", "ов", "ни", "ра", "во", "ко", "ро", "по", "пр", "ос", "не",
        "ер", "от", "ор", "ал", "та", "ет", "ел", "ре", "ол", "ан", "ли", "те", "ть", "го", "он",
        "ка", "ри", "ин", "од", "ла", "де", "ле", "ве", "ва", "ме", "ит", "об", "да", "за", "ло",
        "ес", "ны", "ом", "ам", "им", "ем", "ил", "ся", "ак", "ат", "ут", "че",
    },
    "uk": {
        "на", "не", "ст", "но", "то", "ра", "во", "по", "пр", "ов", "ни", "ен", "ко", "ро", "та",
        "ти", "ли", "те", "го", "он", "ка", "ри", "ін", "од", "ла", "де", "ле", "ве", "ва", "ме",
        "що", "як", "це", "ві", "її", "дя", "до", "за", "ло", "ся", "ак", "ат", "ут", "че", "бі",
        "ні", "ть", "ет", "ал", "ан", "ор", "ер", "ос", "ов", "іт", "їх", "єт",
    },
    "be": {
        "на", "не", "ст", "но", "то", "ра", "во", "па", "пр", "аў", "ні", "ен", "ка", "ро", "та",
        "ці", "лі", "го", "он", "ры", "ін", "ад", "ла", "дз", "ле", "ве", "ва", "ме", "шт", "як",
        "гэ", "ён", "да", "за", "ло", "ся", "ак", "ат", "ут", "ча", "бы", "ўс", "ць",
    },
    "kk": {
        "ар", "ан", "ал", "ен", "ер", "ел", "ын", "ып", "ды", "ді", "ты", "ті", "ла", "ле", "да",
        "де", "та", "те", "ба", "бе", "қа", "ке", "са", "се", "жа", "же", "ма", "ме", "на", "не",
        "ақ", "ек", "ол", "ор", "ау", "еу", "үш", "өз", "бір", "үс",
    },
    "bg": {
        "на", "то", "ра", "ст", "та", "но", "ен", "ко", "пр", "по", "за", "не", "ов", "ни", "во",
        "от", "ор", "ал", "ет", "ел", "ре", "ан", "ли", "те", "го", "он", "ка", "ри", "ин", "од",
        "ла", "де", "ле", "ве", "ва", "ме", "ит", "да", "ло", "че", "съ", "къ", "бъ", "въ",
    },
    "en": {
        "th", "he", "in", "er", "an", "re", "on", "at", "en", "nd", "ti", "es", "or", "te", "of",
        "ed", "is", "it", "al", "ar", "st", "to", "nt", "ng", "se", "ha", "as", "ou", "io", "le",
        "ve", "co", "me", "de", "hi", "ri", "ro", "ic", "ne", "ea", "ra", "ce", "li", "ch", "ll",
        "be", "ma", "si", "om", "ur", "ca", "el", "ta", "la", "ns", "di", "fo", "ho", "pe", "ec",
    },
    "de": {
        "en", "er", "ch", "de", "ei", "nd", "te", "in", "ie", "ge", "es", "ne", "un", "st", "re",
        "he", "an", "be", "se", "au", "sc", "ht", "di", "ic", "da", "zu", "al", "el", "ng", "ss",
        "it", "et", "le", "si", "ra", "ri", "li", "la", "ue", "ae", "oe", "ür", "ön", "än", "ß",
    },
    "fr": {
        "es", "le", "de", "en", "re", "nt", "on", "er", "te", "el", "an", "se", "et", "la", "ai",
        "it", "me", "ou", "em", "ie", "qu", "ne", "ur", "is", "ec", "ti", "eu", "ar", "co", "ce",
        "tr", "pr", "pa", "po", "vo", "no", "av", "au", "in", "un", "ch", "ée", "és", "èr",
    },
    "es": {
        "de", "en", "es", "el", "la", "os", "ar", "ue", "ra", "er", "as", "on", "an", "re", "or",
        "ad", "al", "nt", "co", "se", "un", "in", "te", "do", "ta", "lo", "st", "ci", "io", "me",
        "pa", "po", "pr", "tr", "qu", "ie", "ia", "ea", "ac", "ic", "ña", "ño", "ón", "ía",
    },
    "it": {
        "er", "re", "en", "on", "to", "ti", "di", "la", "in", "an", "co", "ch", "le", "el", "al",
        "at", "ta", "ar", "ra", "st", "nt", "ne", "te", "de", "ri", "li", "no", "or", "si", "io",
        "il", "pe", "pr", "tr", "un", "un", "ch", "gh", "gl", "gn", "qu", "tt", "ll", "ss",
    },
    "pt": {
        "de", "os", "as", "es", "do", "da", "em", "ar", "er", "ra", "en", "re", "co", "nt", "te",
        "to", "se", "al", "an", "or", "in", "is", "st", "ad", "ta", "na", "no", "pa", "po", "pr",
        "qu", "ue", "ao", "ão", "õe", "nh", "lh", "ch", "ça", "ço",
    },
    "pl": {
        "ie", "ni", "cz", "rz", "sz", "ch", "dz", "na", "po", "pr", "st", "wi", "ze", "en", "er",
        "an", "ow", "al", "el", "ko", "ro", "to", "ta", "ne", "te", "si", "ci", "zi", "ji", "mi",
        "li", "ra", "la", "wa", "za", "do", "od", "go", "mo", "ść", "ć",
    },
    "cs": {
        "ni", "st", "po", "pr", "na", "en", "ov", "ne", "te", "le", "re", "an", "al", "el", "ko",
        "ro", "to", "ta", "se", "je", "de", "ve", "va", "me", "ch", "ou", "ě", "ře", "še", "če",
        "í", "á", "é", "ů",
    },
    "tr": {
        "ar", "er", "an", "en", "in", "la", "le", "da", "de", "ka", "ke", "ta", "te", "ya", "ye",
        "ir", "il", "el", "al", "ol", "ak", "ek", "ma", "me", "na", "ne", "sa", "se", "ba", "be",
        "bi", "di", "ki", "li", "ni", "ri", "si", "ti", "ın", "ır", "ış", "iş",
    },
    "nl": {
        "en", "er", "de", "an", "et", "ee", "ge", "in", "te", "aa", "he", "ie", "on", "el", "al",
        "ij", "oe", "eu", "ui", "ou", "ch", "sc", "st", "nd", "ng", "re", "le", "ne", "be", "ve",
    },
    "el": {
        "αι", "ει", "οι", "ου", "τα", "να", "το", "κα", "τη", "στ", "με", "πο", "πα", "αν", "εν",
        "ον", "ιν", "αρ", "ερ", "ορ", "ια", "ιο", "ισ", "εσ", "ασ", "ος", "ης", "ων", "ης",
    },
    "he": {
        "ים", "ות", "של", "את", "לא", "על", "הא", "לה", "מה", "שה", "ית", "אל", "אנ", "הי", "הו",
        "כל", "בכ", "מכ", "לכ", "ני", "תי", "רי", "לי", "מי", "די", "בי",
    },
    "ar": {
        "ال", "في", "من", "عل", "ان", "ين", "ون", "ات", "ية", "ها", "لا", "ما", "مع", "عن", "إل",
        "لى", "كم", "هم", "نا", "يا", "را", "تا", "سا", "با", "كا",
    },
}

# Unique diacritics / alphabet markers that strongly identify a specific language
LANG_UNIQUE_CHARS = {
    "de": set("äöüß"),
    "fr": set("éèêëàâçùûôîœæ"),
    "es": set("ñáéíóúü¿¡"),
    "it": set("àèéìòóù"),
    "pt": set("ãõçáéíóúâêôà"),
    "pl": set("ąćęłńóśźż"),
    "cs": set("áčďéěíňóřšťúůýž"),
    "sk": set("áäčďéíĺľňóôŕšťúýž"),
    "tr": set("çğıİöşü"),
    "hu": set("áéíóöőúüű"),
    "ro": set("ăâîșțşţ"),
    "sv": set("åäö"),
    "no": set("æøå"),
    "da": set("æøå"),
    "fi": set("äö"),
    "uk": set("іїєґ"),
    "be": set("ўі"),
    "kk": set("әғқңөұүһі"),
    "bg": set("ъ"),
}

# Impossible or extremely unlikely sequences in Russian (strong signal of English typed on RU layout)
RU_IMPOSSIBLE_STARTS = ("ы", "ъ", "ь", "й")
RU_IMPOSSIBLE_BIGRAMS = {
    "йй", "ъъ", "ьь", "ыы", "ъа", "ъо", "ъу", "ъы", "ъи", "ъэ",
    "щж", "шщ", "цщ", "фщ", "жщ", "чщ", "хщ", "гщ", "кщ", "пщ",
    "цж", "цш", "цч", "жф", "шф", "щф", "чф", "фц", "хц", "жц",
    "йщ", "йф", "йх", "йъ", "йь", "йы",
    "пж", "фж", "хж", "гж",
}

EN_VOWELS = set("aeiouy")
LATIN_VOWELS = set("aeiouyäöüáéíóúàèìòùâêîôûãõåøæęóąıěůőűă")
CYR_VOWELS = set("аеёиоуыэюяіїєўәөұү")
GREEK_VOWELS = set("αεηιουωάέήίόύώϊϋΐΰ")
RU_VOWELS = set("аеёиоуыэюя")

DEFAULT_EXCLUDED_APPS = [
    "cmd.exe", "powershell.exe", "pwsh.exe", "wt.exe", "windowsterminal.exe", "conhost.exe",
    "keepass.exe", "keepassxc.exe", "bitwarden.exe", "1password.exe",
]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_ulonglong),
    ]


HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_longlong, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = ctypes.c_longlong
user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
user32.UnhookWindowsHookEx.restype = wintypes.BOOL
user32.GetKeyboardLayout.argtypes = [wintypes.DWORD]
user32.GetKeyboardLayout.restype = wintypes.HKL
user32.GetKeyboardLayoutList.argtypes = [ctypes.c_int, ctypes.POINTER(wintypes.HKL)]
user32.GetKeyboardLayoutList.restype = ctypes.c_int
user32.VkKeyScanExW.argtypes = [wintypes.WCHAR, wintypes.HKL]
user32.VkKeyScanExW.restype = ctypes.c_short
user32.MapVirtualKeyExW.argtypes = [wintypes.UINT, wintypes.UINT, wintypes.HKL]
user32.MapVirtualKeyExW.restype = wintypes.UINT
user32.ToUnicodeEx.argtypes = [
    wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_ubyte),
    wintypes.LPWSTR, ctypes.c_int, wintypes.UINT, wintypes.HKL
]
user32.ToUnicodeEx.restype = ctypes.c_int


def hkl_to_lang_code(hkl) -> str:
    if not hkl:
        return "en"
    lang_id = int(hkl) & 0xFFFF
    primary = lang_id & 0x3FF
    return PRIMARY_LANG_MAP.get(primary, (f"l{primary:02x}", f"Lang ({primary:02X})"))[0]


def hkl_to_lang_label(hkl) -> str:
    if not hkl:
        return "English (EN)"
    lang_id = int(hkl) & 0xFFFF
    primary = lang_id & 0x3FF
    return PRIMARY_LANG_MAP.get(primary, (f"l{primary:02x}", f"Layout 0x{lang_id:04X}"))[1]


def get_installed_layouts():
    """Returns list of (hkl_int, lang_code, label) for all keyboard layouts installed in Windows."""
    count = user32.GetKeyboardLayoutList(0, None)
    if count <= 0:
        return []
    arr = (wintypes.HKL * count)()
    got = user32.GetKeyboardLayoutList(count, arr)
    result = []
    seen = set()
    for i in range(got):
        h = int(arr[i])
        if h not in seen:
            seen.add(h)
            result.append((h, hkl_to_lang_code(h), hkl_to_lang_label(h)))
    return result


def get_foreground_hkl():
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    tid = user32.GetWindowThreadProcessId(hwnd, None)
    return int(user32.GetKeyboardLayout(tid))


def vk_to_char(vk: int, sc: int, shift: bool, caps: bool, hkl) -> str:
    """Translates a physical key (vk + scanCode) to Unicode under a specific Windows HKL."""
    key_state = (ctypes.c_ubyte * 256)()
    if shift:
        key_state[VK_SHIFT] = 0x80
    if caps:
        key_state[VK_CAPITAL] = 0x01
    buf = ctypes.create_unicode_buffer(8)
    res = user32.ToUnicodeEx(vk, sc, key_state, buf, 8, 0, hkl)
    if res == 1:
        return buf.value[0]
    # Clear dead-key buffer if res < 0
    if res < 0:
        user32.ToUnicodeEx(vk, sc, key_state, buf, 8, 0, hkl)
    return ""


def convert_text_between_hkls(text: str, src_hkl, dst_hkl) -> str:
    """
    Converts arbitrary text from src_hkl to dst_hkl using real Windows physical key mappings.
    Translates via hardware scan code (MAPVK_VK_TO_VSC -> MAPVK_VSC_TO_VK_EX) so QWERTY <-> QWERTZ
    (German/Czech), QWERTY <-> AZERTY (French), Latin <-> Cyrillic, and Greek/Hebrew/Arabic
    all map the exact physical key.
    """
    if not text:
        return ""
    src_lang = hkl_to_lang_code(src_hkl)
    dst_lang = hkl_to_lang_code(dst_hkl)

    # Fast exact path for standard RU <-> EN
    if src_lang == "en" and dst_lang == "ru":
        return text.translate(EN_TO_RU)
    if src_lang == "ru" and dst_lang == "en":
        return text.translate(RU_TO_EN)

    out = []
    for ch in text:
        if ch in (" ", "\t", "\r", "\n"):
            out.append(ch)
            continue
        vk_res = user32.VkKeyScanExW(ch, src_hkl)
        if vk_res == -1:
            out.append(ch)
            continue
        vk_src = vk_res & 0xFF
        shift_state = (vk_res >> 8) & 0xFF
        if shift_state & 0x06:  # Ctrl or AltGr combo — keep as is
            out.append(ch)
            continue
        shift = bool(shift_state & 0x01)
        sc = user32.MapVirtualKeyExW(vk_src, 0, src_hkl)  # MAPVK_VK_TO_VSC
        vk_dst = user32.MapVirtualKeyExW(sc, 3, dst_hkl) if sc else 0  # MAPVK_VSC_TO_VK_EX
        if not vk_dst:
            vk_dst = vk_src
        mapped = vk_to_char(vk_dst, sc, shift, False, dst_hkl)
        out.append(mapped if mapped else ch)
    return "".join(out)


def _is_cyrillic_char(c: str) -> bool:
    return ("\u0400" <= c <= "\u04FF")


def _is_latin_char(c: str) -> bool:
    return ("a" <= c <= "z") or ("\u00C0" <= c <= "\u024F")


def _is_greek_char(c: str) -> bool:
    return ("\u0370" <= c <= "\u03FF")


def _is_hebrew_char(c: str) -> bool:
    return ("\u0590" <= c <= "\u05FF")


def _is_arabic_char(c: str) -> bool:
    return ("\u0600" <= c <= "\u06FF")


def _lang_script(lang: str) -> str:
    if lang in CYRILLIC_LANGS:
        return "cyrillic"
    if lang in LATIN_LANGS:
        return "latin"
    if lang == "el":
        return "greek"
    if lang == "he":
        return "hebrew"
    if lang == "ar":
        return "arabic"
    return "other"


def _score_word_in_lang(word: str, lang: str) -> float:
    """
    Heuristic score of how natural `word` looks in language `lang`.
    Supports all Cyrillic, Latin (QWERTY/QWERTZ/AZERTY), Greek, Hebrew, and Arabic layouts.
    Higher = more likely valid word in `lang`.
    """
    if not word:
        return -10.0

    w = word.lower()
    score = 0.0

    # Letters mixed with , . ; ' [ ] ` ~ { } : " < > is a strong signal of wrong layout
    # (e.g. 'ghbdtn', 'vj;tn'->'может', 'ma;ana'->'mañana', 'f[r'->'für')
    has_alpha = any(c.isalpha() for c in w)
    punct_in_word = sum(1 for c in w if c in ",.;'[]`~{}:\"<>")
    if has_alpha and punct_in_word > 0:
        score -= 6.0 * punct_in_word

    # Exact match in high-frequency common dictionary
    if w in LANG_COMMON_WORDS.get(lang, ()):
        score += 12.0

    # Unique language diacritics / native letters boost
    uniq = LANG_UNIQUE_CHARS.get(lang)
    if uniq:
        uniq_hits = sum(1 for c in w if c in uniq)
        if uniq_hits > 0:
            score += min(4.0, 2.0 * uniq_hits)

    script = _lang_script(lang)
    bgs = LANG_BIGRAMS.get(lang, set())

    if script == "cyrillic":
        cyr = sum(1 for c in w if _is_cyrillic_char(c))
        if cyr == len(w):
            score += 2.0
        elif cyr == 0:
            score -= 8.0

        # Russian/Ukrainian/Belarusian impossible starts & bigrams
        if lang in ("ru", "uk", "be"):
            if len(w) >= 2 and w[0] in RU_IMPOSSIBLE_STARTS:
                score -= 5.0
            if len(w) >= 2 and w[0] == "й" and w[1] not in ("о", "е", "а"):
                score -= 5.0

        for i in range(len(w) - 1):
            bg = w[i:i + 2]
            if lang in ("ru", "uk", "be") and bg in RU_IMPOSSIBLE_BIGRAMS:
                score -= 4.5
            if bg in bgs:
                score += 1.2

        vowels = sum(1 for c in w if c in CYR_VOWELS)
        if len(w) >= 3 and vowels == 0:
            score -= 4.5
        elif len(w) >= 4:
            cons_run = 0
            for c in w:
                if _is_cyrillic_char(c) and c not in CYR_VOWELS and c not in ("ь", "ъ"):
                    cons_run += 1
                    if cons_run >= 5:
                        score -= 3.5
                else:
                    cons_run = 0

    elif script == "latin":
        lat = sum(1 for c in w if _is_latin_char(c))
        if lat == len(w):
            score += 2.0
        elif lat == 0:
            score -= 8.0

        # English words don't normally contain non-ASCII diacritics
        if lang == "en" and any(not ("a" <= c <= "z") and c.isalpha() for c in w):
            score -= 3.0

        for i in range(len(w) - 1):
            if w[i:i + 2] in bgs:
                score += 1.2

        vowel_set = (LATIN_VOWELS | {"r", "l"}) if lang in ("cs", "sk") else (EN_VOWELS if lang == "en" else LATIN_VOWELS)
        vowels = sum(1 for c in w if c in vowel_set)
        if len(w) >= 3 and vowels == 0:
            score -= 5.0

        max_cons = 5 if lang in ("de", "pl", "cs", "sk", "nl") else 4
        cons_run = 0
        for c in w:
            if _is_latin_char(c) and c not in vowel_set:
                cons_run += 1
                if cons_run >= max_cons:
                    score -= 3.5
            else:
                cons_run = 0

    elif script == "greek":
        gr = sum(1 for c in w if _is_greek_char(c))
        if gr == len(w):
            score += 2.0
        elif gr == 0:
            score -= 8.0
        for i in range(len(w) - 1):
            if w[i:i + 2] in bgs:
                score += 1.2
        if len(w) >= 3 and sum(1 for c in w if c in GREEK_VOWELS) == 0:
            score -= 4.5

    elif script == "hebrew":
        he = sum(1 for c in w if _is_hebrew_char(c))
        if he == len(w):
            score += 2.0
        elif he == 0:
            score -= 8.0
        for i in range(len(w) - 1):
            if w[i:i + 2] in bgs:
                score += 1.2

    elif script == "arabic":
        ar = sum(1 for c in w if _is_arabic_char(c))
        if ar == len(w):
            score += 2.0
        elif ar == 0:
            score -= 8.0
        for i in range(len(w) - 1):
            if w[i:i + 2] in bgs:
                score += 1.2

    else:
        for i in range(len(w) - 1):
            if w[i:i + 2] in bgs:
                score += 1.1

    return score


def detect_wrong_layout_conversion(word: str, current_hkl, installed_layouts, excluded_words=None, learned_conversions=None):
    """
    Decides whether `word` typed under `current_hkl` was actually intended in another installed layout.
    Respects permanent excluded_words first, then permanent learned_conversions (auto-education),
    then runs multi-language heuristic scoring.
    Returns (converted_word, target_hkl) or None if no auto-switch should happen.
    """
    if not word or len(word) < 2:
        return None

    w_lower = word.lower()
    if excluded_words and w_lower in excluded_words:
        return None

    cur_lang = hkl_to_lang_code(current_hkl)

    # Check persistent auto-education dictionary (SwitchER64-style learned words)
    if learned_conversions:
        edu_key = f"{cur_lang}:{w_lower}"
        target_lang = learned_conversions.get(edu_key)
        if target_lang and target_lang != cur_lang:
            for hkl, lang_code, _ in installed_layouts:
                if lang_code == target_lang:
                    cand = convert_text_between_hkls(word, current_hkl, hkl)
                    if cand and cand != word:
                        return (cand, hkl)

    # Ignore URLs, emails, paths, numbers, snake_case identifiers, short ALL-CAPS acronyms
    if any(ch.isdigit() for ch in word):
        return None
    if any(tok in w_lower for tok in ("http", "www.", "@", "://", "\\", "/", "_")):
        return None
    if len(word) <= 4 and word.isupper() and word.isalpha():
        return None

    cur_score = _score_word_in_lang(word, cur_lang)

    best = None
    best_gain = 0.0

    for hkl, lang_code, _ in installed_layouts:
        if hkl == current_hkl or lang_code == cur_lang:
            continue
        cand = convert_text_between_hkls(word, current_hkl, hkl)
        if not cand or cand == word:
            continue
        cand_score = _score_word_in_lang(cand, lang_code)
        gain = cand_score - cur_score

        # Strong threshold to prevent false positives on real words
        min_gain = 4.5 if len(word) >= 3 else 7.0
        if gain >= min_gain and cand_score > 1.0 and gain > best_gain:
            best_gain = gain
            best = (cand, hkl)

    return best


# Common Latin abbreviations / technical prefixes that must NOT trigger live mid-word switching
LIVE_SAFE_EN_PREFIXES = {
    "http", "https", "www", "html", "css", "xml", "json", "sql", "php", "cpp",
    "src", "str", "std", "int", "def", "cls", "cfg", "cmd", "ctrl", "alt", "del",
    "esc", "tab", "pdf", "jpg", "jpeg", "png", "gif", "svg", "mp3", "mp4", "avi",
    "mkv", "zip", "rar", "exe", "dll", "msi", "bat", "ps1", "py", "js", "ts",
    "tsx", "jsx", "vk", "tg", "id", "ip", "url", "uri", "api", "sdk", "cli", "gui",
    "cpu", "gpu", "ram", "ssd", "hdd", "usb", "hdmi", "rgb", "fps", "dpi", "vpn",
    "dns", "ssh", "ftp", "tcp", "udp", "ssl", "tls", "jwt", "npm", "pip", "git",
    "svn", "omg", "lol", "btw", "idk", "imo", "tbh", "thx", "pls", "plz", "msg",
    "txt", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "csv", "log", "tmp", "bak",
    "ini", "env", "yml", "yaml", "toml", "rst", "org", "com", "net", "edu", "gov",
    "chr", "sch", "scr", "spl", "spr", "str", "thr", "sync", "lynx", "myth",
    "rhythm", "crypt", "gym", "fly", "sky", "try", "dry", "cry", "fry", "shy",
    "why", "spy", "ply", "sly", "wry", "btw", "brb", "afk", "fyi", "asap", "faq",
}


def detect_live_prefix_conversion(prefix: str, current_hkl, installed_layouts, excluded_words=None, learned_conversions=None):
    """
    High-confidence mid-word ("на лету") wrong-layout detector.
    Runs while the user is still typing a word (len >= 3) without waiting for Space.
    Uses stricter thresholds than post-space detection to prevent false positives on valid words/acronyms.
    Returns (converted_prefix, target_hkl) or None.
    """
    if not prefix or len(prefix) < 3:
        return None

    w_lower = prefix.lower()
    if excluded_words and w_lower in excluded_words:
        return None
    if w_lower in LIVE_SAFE_EN_PREFIXES:
        return None
    if w_lower.startswith(("http", "www", "ftp")):
        return None

    # Ignore numbers, URLs, paths, snake_case, and ALL-CAPS acronyms while typing
    if any(ch.isdigit() for ch in prefix):
        return None
    if any(tok in w_lower for tok in ("@", "://", "\\", "/", "_")):
        return None
    if prefix.isupper() and prefix.isalpha():
        return None

    cur_lang = hkl_to_lang_code(current_hkl)

    # Check persistent auto-education dictionary first
    if learned_conversions:
        edu_key = f"{cur_lang}:{w_lower}"
        target_lang = learned_conversions.get(edu_key)
        if target_lang and target_lang != cur_lang:
            for hkl, lang_code, _ in installed_layouts:
                if lang_code == target_lang:
                    cand = convert_text_between_hkls(prefix, current_hkl, hkl)
                    if cand and cand != prefix:
                        return (cand, hkl)

    cur_score = _score_word_in_lang(prefix, cur_lang)
    is_cur_common = w_lower in LANG_COMMON_WORDS.get(cur_lang, ())

    # Require the current prefix to look unnatural, unless len >= 4 and candidate is a known common word
    max_cur_score = -2.0 if len(prefix) == 3 else -1.0
    if len(prefix) == 3 and cur_score > max_cur_score:
        return None
    if is_cur_common:
        return None

    best = None
    best_gain = 0.0

    for hkl, lang_code, _ in installed_layouts:
        if hkl == current_hkl or lang_code == cur_lang:
            continue
        cand = convert_text_between_hkls(prefix, current_hkl, hkl)
        if not cand or cand == prefix:
            continue

        # Never live-switch into a candidate with impossible Cyrillic starts/bigrams
        cand_lower = cand.lower()
        if lang_code in ("ru", "uk", "be"):
            if cand_lower[0] in RU_IMPOSSIBLE_STARTS:
                continue
            if any(cand_lower[i:i + 2] in RU_IMPOSSIBLE_BIGRAMS for i in range(len(cand_lower) - 1)):
                continue

        cand_score = _score_word_in_lang(cand, lang_code)
        gain = cand_score - cur_score
        is_cand_common = cand_lower in LANG_COMMON_WORDS.get(lang_code, ())

        if cur_score > max_cur_score:
            # Only allow if len >= 4 and candidate is a high-confidence common word in target language
            if not (len(prefix) >= 4 and is_cand_common and gain >= 10.0):
                continue

        if len(prefix) == 3:
            min_cand = 2.0 if cur_score <= -6.0 else 2.8
            min_gain = 6.8
        else:
            min_cand = 2.0 if cur_score <= -6.0 else 2.5
            min_gain = 6.5

        if cand_score >= min_cand and gain >= min_gain and gain > best_gain:
            best_gain = gain
            best = (cand, hkl)

    return best


def _send_backspaces_fast(count: int):
    """Sends `count` Backspace keystrokes in a single atomic SendInput batch (~1 ms)."""
    if count <= 0:
        return
    sc = user32.MapVirtualKeyW(VK_BACK, 0)
    inputs = []
    for _ in range(count):
        inputs.append(_make_key_input(VK_BACK, sc, 0))
        inputs.append(_make_key_input(VK_BACK, sc, KEYEVENTF_KEYUP))
    arr = (INPUT * len(inputs))(*inputs)
    user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))


def _send_unicode_string_fast(text: str):
    """Sends a Unicode string in a single atomic SendInput batch (~1 ms)."""
    if not text:
        return
    inputs = []
    for ch in text:
        code = ord(ch)
        inputs.append(_make_key_input(0, code, KEYEVENTF_UNICODE))
        inputs.append(_make_key_input(0, code, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
    arr = (INPUT * len(inputs))(*inputs)
    user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))


def _make_key_input(vk=0, scan=0, flags=0):
    inp = INPUT()
    inp.type = INPUT_KEYBOARD
    inp.u.ki.wVk = vk
    inp.u.ki.wScan = scan
    inp.u.ki.dwFlags = flags
    inp.u.ki.dwExtraInfo = SYNTHETIC_EXTRA_INFO
    return inp


def _send_backspaces(count: int):
    if count <= 0:
        return
    sc = user32.MapVirtualKeyW(VK_BACK, 0)
    for _ in range(count):
        seq = (INPUT * 2)(
            _make_key_input(VK_BACK, sc, 0),
            _make_key_input(VK_BACK, sc, KEYEVENTF_KEYUP),
        )
        user32.SendInput(2, seq, ctypes.sizeof(INPUT))
        time.sleep(0.004)


def _send_unicode_string(text: str):
    for ch in text:
        code = ord(ch)
        seq = (INPUT * 2)(
            _make_key_input(0, code, KEYEVENTF_UNICODE),
            _make_key_input(0, code, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP),
        )
        user32.SendInput(2, seq, ctypes.sizeof(INPUT))
        time.sleep(0.002)


KEYEVENTF_EXTENDEDKEY = 0x0001


def _release_modifiers():
    """Releases LShift/RShift/Shift/LAlt/RAlt/Alt so Ctrl+C / Ctrl+V never turns into Ctrl+Shift+C."""
    released = False
    for mod_vk, is_ext in (
        (VK_RSHIFT, True),
        (VK_LSHIFT, False),
        (VK_SHIFT, False),
        (VK_RMENU, True),
        (VK_LMENU, False),
        (VK_MENU, False),
    ):
        if user32.GetAsyncKeyState(mod_vk) & 0x8000:
            flags = KEYEVENTF_KEYUP | (KEYEVENTF_EXTENDEDKEY if is_ext else 0)
            up = _make_key_input(mod_vk, user32.MapVirtualKeyW(mod_vk, 0), flags)
            user32.SendInput(1, ctypes.byref(up), ctypes.sizeof(INPUT))
            released = True
    if released:
        time.sleep(0.03)


def _send_ctrl_key(vk_key: int, is_extended: bool = False):
    _release_modifiers()
    sc_ctrl = user32.MapVirtualKeyW(VK_LCONTROL, 0)
    sc_k = user32.MapVirtualKeyW(vk_key, 0)
    k_down_flags = KEYEVENTF_EXTENDEDKEY if is_extended else 0
    k_up_flags = KEYEVENTF_KEYUP | (KEYEVENTF_EXTENDEDKEY if is_extended else 0)

    seq_down = (INPUT * 2)(
        _make_key_input(VK_LCONTROL, sc_ctrl, 0),
        _make_key_input(vk_key, sc_k, k_down_flags),
    )
    user32.SendInput(2, seq_down, ctypes.sizeof(INPUT))
    time.sleep(0.025)
    seq_up = (INPUT * 2)(
        _make_key_input(vk_key, sc_k, k_up_flags),
        _make_key_input(VK_LCONTROL, sc_ctrl, KEYEVENTF_KEYUP),
    )
    user32.SendInput(2, seq_up, ctypes.sizeof(INPUT))


def _switch_window_layout(hwnd, target_hkl):
    if hwnd and target_hkl:
        try:
            user32.PostMessageW(hwnd, WM_INPUTLANGCHANGEREQUEST, 0, target_hkl)
        except Exception as e:
            logger.debug("WM_INPUTLANGCHANGEREQUEST failed: %s", e)


def _send_shift_left(count: int):
    """Re-selects `count` characters to the left of the caret so repeated case/layout toggles work."""
    if count <= 0 or count > 200:
        return
    _release_modifiers()
    sc_shift = user32.MapVirtualKeyW(VK_LSHIFT, 0)
    sc_left = user32.MapVirtualKeyW(0x25, 0)  # VK_LEFT
    down_shift = _make_key_input(VK_LSHIFT, sc_shift, 0)
    user32.SendInput(1, ctypes.byref(down_shift), ctypes.sizeof(INPUT))
    time.sleep(0.015)
    for _ in range(count):
        seq = (INPUT * 2)(
            _make_key_input(0x25, sc_left, KEYEVENTF_EXTENDEDKEY),
            _make_key_input(0x25, sc_left, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP),
        )
        user32.SendInput(2, seq, ctypes.sizeof(INPUT))
        time.sleep(0.002)
    time.sleep(0.01)
    up_shift = _make_key_input(VK_LSHIFT, sc_shift, KEYEVENTF_KEYUP)
    user32.SendInput(1, ctypes.byref(up_shift), ctypes.sizeof(INPUT))


def _replace_selection_text(new_text: str, old_clip: str, reselect: bool = True):
    """
    Replaces currently selected text with `new_text` without eating surrounding spaces.
    - Short single-line text: typed via SendInput(KEYEVENTF_UNICODE) so Smart-Paste in Chrome/Word
      never deletes the space before the word.
    - Long or multi-line text: pasted via Ctrl+V with clipboard restoration.
    Restores selection afterward via Shift+Left so user can press the hotkey multiple times in a row.
    """
    use_unicode = ("\n" not in new_text) and ("\r" not in new_text) and (len(new_text) <= 80)
    try:
        if use_unicode:
            _release_modifiers()
            _send_unicode_string(new_text)
            time.sleep(0.02)
        else:
            pyperclip.copy(new_text)
            time.sleep(0.03)
            _send_ctrl_key(0x56)  # Ctrl+V
            time.sleep(0.08)
    finally:
        try:
            pyperclip.copy(old_clip)
        except Exception:
            pass

    if reselect and ("\n" not in new_text) and ("\r" not in new_text) and len(new_text) <= 120:
        _send_shift_left(len(new_text))


def _cycle_case(text: str) -> str:
    """
    Cycles case cleanly while preserving any leading/trailing whitespace:
    - Single letter: a -> A -> a
    - Word / phrase: lower -> UPPER -> Capitalize/Title -> lower
    """
    if not text:
        return text
    stripped = text.strip()
    if not stripped:
        return text
    lead_len = len(text) - len(text.lstrip())
    trail_len = len(text) - len(text.rstrip())
    lead_ws = text[:lead_len]
    trail_ws = text[len(text) - trail_len:] if trail_len > 0 else ""
    core = text[lead_len:len(text) - trail_len if trail_len > 0 else len(text)]

    alpha_cnt = sum(1 for ch in core if ch.isalpha())
    if alpha_cnt <= 1:
        new_core = core.upper() if core.islower() else core.lower()
    elif core.islower():
        new_core = core.upper()
    elif core.isupper():
        new_core = core.capitalize() if len(core.split()) == 1 else core.title()
    else:
        new_core = core.lower()
    return lead_ws + new_core + trail_ws


def _parse_simple_hotkey(hk_str: str):
    """
    Parses any switcher hotkey string like 'Pause', 'RShift+Pause', 'Shift+Pause',
    'RShift+Down', 'RShift+Up', 'RShift+Num+', 'RShift+]', 'Ctrl+Alt+S', 'F9', 'Выкл'.
    """
    if not hk_str or hk_str.strip().lower() in ("none", "выкл", "off", ""):
        return None
    raw = hk_str.strip()
    # Handle trailing '+' in 'RShift+Num+' or 'Ctrl++'
    if raw.upper().endswith("NUM+"):
        prefix = raw[:-4].rstrip("+")
        parts = [p.strip().upper() for p in prefix.split("+") if p.strip()] + ["NUM+"]
    elif raw.endswith("++"):
        prefix = raw[:-2].rstrip("+")
        parts = [p.strip().upper() for p in prefix.split("+") if p.strip()] + ["="]
    else:
        parts = [p.strip().upper() for p in raw.split("+") if p.strip()]
    if not parts:
        return None
    mods = set()
    key = parts[-1]
    for p in parts[:-1]:
        if p in ("CTRL", "CONTROL", "LCTRL", "RCTRL"):
            mods.add(p if p in ("LCTRL", "RCTRL") else "CTRL")
        elif p == "RSHIFT":
            mods.add("RSHIFT")
        elif p == "LSHIFT":
            mods.add("LSHIFT")
        elif p == "SHIFT":
            mods.add("SHIFT")
        elif p in ("ALT", "LALT", "RALT"):
            mods.add(p if p in ("LALT", "RALT") else "ALT")
    vk_table = {
        "PAUSE": VK_PAUSE,
        "BREAK": VK_PAUSE,
        "DOWN": 0x28,
        "UP": 0x26,
        "LEFT": 0x25,
        "RIGHT": 0x27,
        "HOME": 0x24,
        "END": 0x23,
        "PGUP": 0x21,
        "PRIOR": 0x21,
        "PGDN": 0x22,
        "NEXT": 0x22,
        "INSERT": 0x2D,
        "INS": 0x2D,
        "DELETE": 0x2E,
        "DEL": 0x2E,
        "SPACE": 0x20,
        "TAB": 0x09,
        "BACKSPACE": 0x08,
        "NUM+": 0x6B,
        "NUM_PLUS": 0x6B,
        "KP_ADD": 0x6B,
        "NUM-": 0x6D,
        "KP_SUBTRACT": 0x6D,
        "NUM*": 0x6A,
        "KP_MULTIPLY": 0x6A,
        "NUM/": 0x6F,
        "KP_DIVIDE": 0x6F,
        "[": 0xDB,
        "LBRACKET": 0xDB,
        "]": 0xDD,
        "RBRACKET": 0xDD,
        ";": 0xBA,
        "'": 0xDE,
        ",": 0xBC,
        ".": 0xBE,
        "/": 0xBF,
        "\\": 0xDC,
        "`": 0xC0,
        "-": 0xBD,
        "=": 0xBB,
        "SCROLLLOCK": VK_SCROLL,
        "SCROLL": VK_SCROLL,
        "F1": 0x70, "F2": 0x71, "F3": 0x72, "F4": 0x73, "F5": 0x74, "F6": 0x75,
        "F7": 0x76, "F8": 0x77, "F9": 0x78, "F10": 0x79, "F11": 0x7A, "F12": 0x7B,
    }
    vk = vk_table.get(key, 0)
    if vk == 0 and len(key) == 1 and (("A" <= key <= "Z") or ("0" <= key <= "9")):
        vk = ord(key)
    if vk == 0:
        return None
    return (frozenset(mods), vk)


def _hotkey_matches(parsed_hk, pressed_mods: set, vk: int) -> bool:
    if not parsed_hk:
        return False
    req_mods, req_vk = parsed_hk
    if vk != req_vk:
        return False
    # Check CTRL / LCTRL / RCTRL
    has_lctrl = "LCTRL" in pressed_mods
    has_rctrl = "RCTRL" in pressed_mods
    has_ctrl = has_lctrl or has_rctrl or ("CTRL" in pressed_mods)
    if "RCTRL" in req_mods:
        if not has_rctrl:
            return False
    elif "LCTRL" in req_mods:
        if not has_lctrl:
            return False
    elif "CTRL" in req_mods:
        if not has_ctrl:
            return False
    elif has_ctrl:
        return False

    # Check ALT / LALT / RALT
    has_lalt = "LALT" in pressed_mods
    has_ralt = "RALT" in pressed_mods
    has_alt = has_lalt or has_ralt or ("ALT" in pressed_mods)
    if "RALT" in req_mods:
        if not has_ralt:
            return False
    elif "LALT" in req_mods:
        if not has_lalt:
            return False
    elif "ALT" in req_mods:
        if not has_alt:
            return False
    elif has_alt:
        return False

    # Check SHIFT / RSHIFT / LSHIFT
    if "RSHIFT" in req_mods:
        return "RSHIFT" in pressed_mods
    if "LSHIFT" in req_mods:
        return "LSHIFT" in pressed_mods
    if "SHIFT" in req_mods:
        return ("RSHIFT" in pressed_mods) or ("LSHIFT" in pressed_mods)
    return ("RSHIFT" not in pressed_mods) and ("LSHIFT" not in pressed_mods)


class LayoutSwitcher:
    """
    SwitchER64-inspired multi-language keyboard layout switcher:
    - Auto-corrects words typed in the wrong Windows keyboard layout (any installed layouts)
    - Manual hotkey to convert the last typed word (default: Pause)
    - Manual hotkey to convert selected text (default: Shift+Pause)
    - Manual hotkey to cycle text case (default: ScrollLock)
    - Excluded apps & excluded words + session auto-learning on manual undo
    """
    def __init__(self, config_manager, clipboard_manager=None):
        self.config = config_manager
        self.clipboard_manager = clipboard_manager
        self._running = False
        self._hook = None
        self._mouse_hook = None
        self._hook_thread = None
        self._hook_thread_id = None
        self._worker_thread = None
        self._queue = queue.Queue()
        self._hook_proc_ref = None
        self._mouse_proc_ref = None

        # Typing buffer: list of (vk, scanCode, shift, caps, char, hkl)
        self._buffer = []
        self._word_already_switched = False
        self._last_word_info = None  # (word_str, hkl, trailing_char)
        self._last_auto_converted = None  # (orig_word, new_word, orig_hkl, new_hkl, timestamp)
        self._session_cancelled_words = set()
        self._phys_mods = set()  # Real physical modifier state (immune to our synthetic SendInput KEYUPs)
        self._swallowed_vks = set()
        self._is_busy = False
        self._paused = False
        self._lock = threading.Lock()

        # Persistent SwitchER64-style auto-learning & auto-exclusion dictionary
        self._dict_path = os.path.join(self.config.config_dir, "switcher_dictionary.json")
        self._auto_exclude = set()       # Permanently excluded words (after 2 undos)
        self._auto_edu = {}              # Permanently learned conversions {"src_lang:word": "dst_lang"} (after 2 manual fixes)
        self._undo_counts = {}           # {word_lower: count}
        self._manual_counts = {}         # {"src_lang:word->dst_lang": count}
        self._load_dictionary()

        self.refresh_settings()

    def _load_dictionary(self):
        if os.path.isfile(self._dict_path):
            try:
                with open(self._dict_path, "r", encoding="utf-8") as f:
                    d = json.load(f)
                self._auto_exclude = {str(w).lower() for w in d.get("auto_exclude", []) if w}
                self._auto_edu = {str(k).lower(): str(v).lower() for k, v in d.get("auto_edu", {}).items()}
                self._undo_counts = {str(k).lower(): int(v) for k, v in d.get("undo_counts", {}).items()}
                self._manual_counts = {str(k).lower(): int(v) for k, v in d.get("manual_counts", {}).items()}
            except Exception as e:
                logger.warning("Failed to load switcher dictionary: %s", e)

    def _save_dictionary(self):
        try:
            os.makedirs(os.path.dirname(self._dict_path), exist_ok=True)
            data = {
                "auto_exclude": sorted(self._auto_exclude),
                "auto_edu": self._auto_edu,
                "undo_counts": self._undo_counts,
                "manual_counts": self._manual_counts,
            }
            with open(self._dict_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
        except Exception as e:
            logger.warning("Failed to save switcher dictionary: %s", e)

    def get_dictionary_stats(self):
        return len(self._auto_edu), len(self._auto_exclude)

    def open_dictionary_file(self):
        """Ensures switcher_dictionary.json exists and opens it in the default editor."""
        if not os.path.isfile(self._dict_path):
            self._save_dictionary()
        try:
            os.startfile(self._dict_path)
        except Exception as e:
            logger.warning("Could not open switcher dictionary: %s", e)

    def reset_dictionary(self):
        with self._lock:
            self._auto_exclude.clear()
            self._auto_edu.clear()
            self._undo_counts.clear()
            self._manual_counts.clear()
            self._session_cancelled_words.clear()
        self._save_dictionary()
        logger.info("Switcher auto-education & auto-exclude dictionary cleared.")

    def _record_undo_exclusion(self, orig_word: str, src_hkl):
        """SwitchER64 SpinCountAutoExclude=2: after 2 undos of auto-switch, permanently exclude the word."""
        if not self.auto_education or not orig_word:
            return
        w = orig_word.strip().lower()
        if not w:
            return
        self._session_cancelled_words.add(w)
        # Remove from auto_edu if it was previously learned
        src_lang = hkl_to_lang_code(src_hkl)
        self._auto_edu.pop(f"{src_lang}:{w}", None)
        cnt = self._undo_counts.get(w, 0) + 1
        self._undo_counts[w] = cnt
        if cnt >= 2:
            self._auto_exclude.add(w)
            logger.info("Permanently added '%s' to auto-exclude dictionary (undone %d times).", w, cnt)
        self._save_dictionary()

    def _record_manual_conversion(self, orig_word: str, src_hkl, dst_hkl):
        """SwitchER64 SpinCountAutoEducation=2: after 2 manual fixes of the same word, learn it permanently."""
        if not self.auto_education or not orig_word or len(orig_word.strip()) < 2:
            return
        w = orig_word.strip().lower()
        src_lang = hkl_to_lang_code(src_hkl)
        dst_lang = hkl_to_lang_code(dst_hkl)
        if src_lang == dst_lang or w in self._auto_exclude or w in self.excluded_words:
            return
        mkey = f"{src_lang}:{w}->{dst_lang}"
        cnt = self._manual_counts.get(mkey, 0) + 1
        self._manual_counts[mkey] = cnt
        if cnt >= 2:
            self._auto_edu[f"{src_lang}:{w}"] = dst_lang
            logger.info("Permanently learned auto-conversion '%s' (%s -> %s) after %d manual fixes.",
                        w, src_lang, dst_lang, cnt)
        self._save_dictionary()

    def set_paused(self, paused: bool):
        """Temporarily pauses hotkey interception (e.g. while user records a custom hotkey in Settings)."""
        self._paused = bool(paused)
        if not paused:
            self._phys_mods.clear()
            self._swallowed_vks.clear()

    def refresh_settings(self):
        self.enabled = bool(self.config.get("switcher_enabled", True))
        self.auto_switch = bool(self.config.get("switcher_auto", True))
        self.live_switch = bool(self.config.get("switcher_live_switch", True))
        self.auto_education = bool(self.config.get("switcher_auto_education", True))
        self.sound_enabled = bool(self.config.get("sound_enabled", True))

        self.hk_last_word = _parse_simple_hotkey(self.config.get("switcher_hotkey_word", "Pause"))
        self.hk_noswitch = _parse_simple_hotkey(
            self.config.get("switcher_hotkey_noswitch")
            or self.config.get("switcher_hotkey_selection_noswitch", "RShift+Pause")
        )
        self.hk_case = _parse_simple_hotkey(self.config.get("switcher_hotkey_case", "RShift+Up"))
        self.hk_clipboard = _parse_simple_hotkey(self.config.get("clipboard_hotkey", "Alt+V"))

        raw_apps = self.config.get("switcher_excluded_apps", ", ".join(DEFAULT_EXCLUDED_APPS))
        self.excluded_apps = {a.strip().lower() for a in str(raw_apps).split(",") if a.strip()}

        raw_words = self.config.get("switcher_excluded_words", "")
        self.excluded_words = {w.strip().lower() for w in str(raw_words).split(",") if w.strip()}
        # Also protect custom dictation hints/terms from accidental auto-layout switching
        raw_vocab = self.config.get("custom_vocabulary", "")
        if raw_vocab:
            for tok in str(raw_vocab).replace(";", ",").split(","):
                for w in tok.strip().split():
                    if len(w) >= 2:
                        self.excluded_words.add(w.lower())

        self.installed_layouts = get_installed_layouts()
        logger.info(
            "LayoutSwitcher config refreshed: enabled=%s, auto=%s, layouts=%s",
            self.enabled, self.auto_switch, [lbl for _, _, lbl in self.installed_layouts]
        )

    def start(self):
        if self._running:
            return
        self._running = True
        self._worker_thread = threading.Thread(target=self._worker_loop, daemon=True)
        self._worker_thread.start()
        self._hook_thread = threading.Thread(target=self._hook_loop, daemon=True)
        self._hook_thread.start()

    def stop(self):
        self._running = False
        if self._hook_thread_id:
            try:
                user32.PostThreadMessageW(self._hook_thread_id, WM_QUIT, 0, 0)
            except Exception:
                pass
        try:
            self._queue.put_nowait(("quit", None))
        except Exception:
            pass

    def _update_phys_mod(self, vk: int, is_down: bool):
        mod_map = {
            VK_RSHIFT: "RSHIFT",
            VK_LSHIFT: "LSHIFT",
            VK_RCONTROL: "RCTRL",
            VK_LCONTROL: "LCTRL",
            VK_RMENU: "RALT",
            VK_LMENU: "LALT",
        }
        name = mod_map.get(vk)
        if name:
            if is_down:
                self._phys_mods.add(name)
            else:
                self._phys_mods.discard(name)

    def _hook_callback(self, nCode, wParam, lParam):
        if nCode >= 0:
            try:
                kb = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                # Ignore all injected/synthetic keystrokes (our own & Whisper pasted text)
                if (kb.flags & LLKHF_INJECTED) or kb.dwExtraInfo == SYNTHETIC_EXTRA_INFO:
                    return user32.CallNextHookEx(self._hook, nCode, wParam, lParam)

                vk = kb.vkCode
                sc = kb.scanCode
                is_down = wParam in (WM_KEYDOWN, WM_SYSKEYDOWN)
                is_up = wParam in (WM_KEYUP, WM_SYSKEYUP)

                # Always track physical modifier keys even when paused/busy
                if vk in (VK_LSHIFT, VK_RSHIFT, VK_LCONTROL, VK_RCONTROL, VK_LMENU, VK_RMENU):
                    if is_down:
                        self._update_phys_mod(vk, True)
                    elif is_up:
                        self._update_phys_mod(vk, False)
                    return user32.CallNextHookEx(self._hook, nCode, wParam, lParam)

                if self._paused:
                    return user32.CallNextHookEx(self._hook, nCode, wParam, lParam)

                # Swallow matching KEYUP for any hotkey whose KEYDOWN we swallowed
                if is_up:
                    if vk in self._swallowed_vks:
                        self._swallowed_vks.discard(vk)
                        return 1
                    return user32.CallNextHookEx(self._hook, nCode, wParam, lParam)

                if not is_down:
                    return user32.CallNextHookEx(self._hook, nCode, wParam, lParam)

                # Ignore other pure modifier keys
                if vk in (VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN, VK_CAPITAL):
                    return user32.CallNextHookEx(self._hook, nCode, wParam, lParam)

                mods = set(self._phys_mods)

                # Clipboard History integration (active keyboard nav, Alt+V trigger, Ctrl+V passive trigger, dismiss on typing)
                cm = self.clipboard_manager
                if cm is not None and cm.enabled:
                    if cm.is_keyboard_mode_active():
                        if _hotkey_matches(self.hk_clipboard, mods, vk):
                            self._swallowed_vks.add(vk)
                            cm.on_hotkey_pressed()
                            return 1
                        if vk == 0x26:  # Up
                            self._swallowed_vks.add(vk)
                            cm.handle_popup_key("up")
                            return 1
                        if vk == 0x28:  # Down
                            self._swallowed_vks.add(vk)
                            cm.handle_popup_key("down")
                            return 1
                        if vk == 0x0D:  # Enter
                            self._swallowed_vks.add(vk)
                            cm.handle_popup_key("enter")
                            return 1
                        if vk == 0x1B:  # Esc
                            self._swallowed_vks.add(vk)
                            cm.handle_popup_key("esc")
                            return 1
                        if not mods and (0x31 <= vk <= 0x35 or 0x61 <= vk <= 0x65):
                            num = (vk - 0x30) if vk <= 0x35 else (vk - 0x60)
                            self._swallowed_vks.add(vk)
                            cm.handle_popup_key(f"num_{num}")
                            return 1
                        # Any other key dismisses keyboard popup so user can keep typing naturally
                        cm.dismiss_on_any_typing()
                    else:
                        if _hotkey_matches(self.hk_clipboard, mods, vk):
                            self._swallowed_vks.add(vk)
                            cm.on_hotkey_pressed()
                            return 1
                        if (
                            vk == 0x56
                            and (("LCTRL" in mods) or ("RCTRL" in mods))
                            and not (("LALT" in mods) or ("RALT" in mods) or ("LSHIFT" in mods) or ("RSHIFT" in mods))
                        ):
                            cm.on_user_paste_detected()
                        elif cm.is_passive_popup_visible():
                            cm.dismiss_passive_on_typing()

                if not self.enabled:
                    return user32.CallNextHookEx(self._hook, nCode, wParam, lParam)

                # Check manual hotkeys first (3 unified slots: Pause = switch, RShift+Pause = no-switch, RShift+Up = case)
                matched_action = None
                if _hotkey_matches(self.hk_noswitch, mods, vk):
                    matched_action = ("convert_word_or_selection", False)
                elif _hotkey_matches(self.hk_last_word, mods, vk):
                    matched_action = ("convert_word_or_selection", True)
                elif _hotkey_matches(self.hk_case, mods, vk):
                    matched_action = ("change_case", None)

                if matched_action is not None:
                    self._swallowed_vks.add(vk)
                    if not self._is_busy:
                        self._queue.put_nowait(matched_action)
                    return 1  # swallow hotkey completely

                # If Ctrl or Alt is held -> navigation/shortcut, reset typing buffer & last word
                if ("LCTRL" in mods) or ("RCTRL" in mods) or ("LALT" in mods) or ("RALT" in mods):
                    with self._lock:
                        self._buffer.clear()
                        self._last_word_info = None
                        self._word_already_switched = False
                    return user32.CallNextHookEx(self._hook, nCode, wParam, lParam)

                if vk == VK_BACK:
                    with self._lock:
                        if self._buffer:
                            self._buffer.pop()
                        if not self._buffer:
                            self._word_already_switched = False
                    return user32.CallNextHookEx(self._hook, nCode, wParam, lParam)

                if vk in RESET_VKS:
                    with self._lock:
                        self._buffer.clear()
                        self._last_word_info = None
                        self._word_already_switched = False
                    return user32.CallNextHookEx(self._hook, nCode, wParam, lParam)

                # Translate key under foreground window's layout
                hkl = get_foreground_hkl()
                shift = ("RSHIFT" in mods) or ("LSHIFT" in mods)
                caps = bool(user32.GetKeyState(VK_CAPITAL) & 0x0001)
                ch = vk_to_char(vk, sc, shift, caps, hkl)

                if ch:
                    # On Latin layouts (EN/DE/FR/ES...), ';', ':', ',', '.' can be letters in Cyrillic or accented layouts!
                    # Keep them inside the word buffer so 'vj;tn' -> 'может', 'gj,tlf' -> 'победа', 'ma;ana' -> 'mañana'.
                    cur_lang = hkl_to_lang_code(hkl)
                    is_trigger = (ch in {" ", "!", "?"}) or (ch in TRIGGER_CHARS and cur_lang in CYRILLIC_LANGS)
                    if is_trigger:
                        with self._lock:
                            buf_copy = list(self._buffer)
                            self._buffer.clear()
                            self._word_already_switched = False
                        if buf_copy:
                            word = "".join(item[4] for item in buf_copy)
                            word_hkl = buf_copy[-1][5]
                            with self._lock:
                                self._last_word_info = (word, word_hkl, ch)
                            if self.auto_switch and len(self.installed_layouts) >= 2:
                                self._queue.put_nowait(("check_auto", (word, word_hkl, ch)))
                    else:
                        should_check_live = False
                        with self._lock:
                            self._buffer.append((vk, sc, shift, caps, ch, hkl))
                            if len(self._buffer) > 64:
                                self._buffer.pop(0)
                            if (
                                self.auto_switch
                                and self.live_switch
                                and not self._word_already_switched
                                and not self._is_busy
                                and len(self.installed_layouts) >= 2
                                and len(self._buffer) >= 3
                            ):
                                should_check_live = True
                        if should_check_live:
                            self._queue.put_nowait(("check_live", None))
            except Exception as e:
                logger.debug("Hook callback error: %s", e)

        return user32.CallNextHookEx(self._hook, nCode, wParam, lParam)

    def _mouse_callback(self, nCode, wParam, lParam):
        if nCode >= 0 and wParam in (WM_LBUTTONDOWN, 0x0204):  # WM_LBUTTONDOWN or WM_RBUTTONDOWN
            # Dismiss clipboard history popup if user clicked outside its bounds
            cm = self.clipboard_manager
            if cm is not None and cm._popup is not None:
                try:
                    pt = ctypes.cast(lParam, ctypes.POINTER(wintypes.POINT)).contents
                    cm.dismiss_if_outside_click(pt.x, pt.y)
                except Exception:
                    pass
            if wParam == WM_LBUTTONDOWN:
                # User clicked elsewhere -> invalidate typed word buffer so Shift+Up / Pause never backspaces wrong text
                with self._lock:
                    self._buffer.clear()
                    self._last_word_info = None
                    self._word_already_switched = False
        return user32.CallNextHookEx(self._mouse_hook, nCode, wParam, lParam)

    def _hook_loop(self):
        self._hook_thread_id = kernel32.GetCurrentThreadId()
        self._hook_proc_ref = HOOKPROC(self._hook_callback)
        self._mouse_proc_ref = HOOKPROC(self._mouse_callback)
        # For WH_KEYBOARD_LL, hMod=None (0) is the standard, 64-bit-safe Windows convention
        self._hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._hook_proc_ref, None, 0)
        if not self._hook:
            err = ctypes.get_last_error()
            hmod = kernel32.GetModuleHandleW(None)
            self._hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._hook_proc_ref, hmod, 0)
            if not self._hook:
                logger.error("Failed to install WH_KEYBOARD_LL hook! WinError=%d / %d", err, ctypes.get_last_error())
                return

        self._mouse_hook = user32.SetWindowsHookExW(WH_MOUSE_LL, self._mouse_proc_ref, None, 0)

        logger.info("LayoutSwitcher keyboard hook installed (hhook=%s).", self._hook)
        msg = wintypes.MSG()
        while self._running:
            ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if ret <= 0:
                break
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        if self._mouse_hook:
            user32.UnhookWindowsHookEx(self._mouse_hook)
            self._mouse_hook = None
        if self._hook:
            user32.UnhookWindowsHookEx(self._hook)
            self._hook = None
        logger.info("LayoutSwitcher keyboard hook removed.")

    def _is_excluded_foreground(self):
        hwnd = user32.GetForegroundWindow()
        pname = get_process_name_by_hwnd(hwnd)
        return pname in self.excluded_apps, hwnd

    def _next_hkl(self, cur_hkl):
        layouts = get_installed_layouts()
        if not layouts:
            return None
        hkls = [h for h, _, _ in layouts]
        if cur_hkl in hkls:
            idx = (hkls.index(cur_hkl) + 1) % len(hkls)
            return hkls[idx]
        return hkls[0]

    def _worker_loop(self):
        while self._running:
            try:
                action, payload = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue

            if action == "quit":
                break

            try:
                self._is_busy = True
                if action == "check_live":
                    self._handle_live_check()
                elif action == "check_auto":
                    self._handle_auto_check(*payload)
                elif action == "convert_word_or_selection":
                    self._handle_convert_last_word(switch_layout=bool(payload))
                elif action == "change_case":
                    self._handle_change_case()
            except Exception as e:
                logger.exception("LayoutSwitcher worker error on %s: %s", action, e)
            finally:
                self._is_busy = False

    def _handle_live_check(self):
        """Real-time mid-word auto-switch: converts prefix on the fly without waiting for Space."""
        if not self.auto_switch or not self.live_switch:
            return
        is_excl, hwnd = self._is_excluded_foreground()
        if is_excl:
            return

        with self._lock:
            if self._word_already_switched or len(self._buffer) < 3:
                return
            buf_snapshot = list(self._buffer)

        prefix = "".join(item[4] for item in buf_snapshot)
        word_hkl = buf_snapshot[-1][5]
        # Ensure all buffered characters came from the same layout
        if any(item[5] != word_hkl for item in buf_snapshot):
            return

        layouts = get_installed_layouts()
        all_excluded = self.excluded_words | self._auto_exclude | self._session_cancelled_words
        learned = self._auto_edu if self.auto_education else None

        res = detect_live_prefix_conversion(
            prefix, word_hkl, layouts,
            excluded_words=all_excluded,
            learned_conversions=learned
        )
        if not res:
            return

        _, target_hkl = res
        # Tiny pause so the last physical keystroke lands cleanly in the target app
        time.sleep(0.008)

        # Re-read buffer in case user typed 1 more letter in those 8 ms (prevents dropped/mixed letters!)
        with self._lock:
            if self._word_already_switched or len(self._buffer) < len(buf_snapshot):
                return
            latest_buf = list(self._buffer)
            if any(item[5] != word_hkl for item in latest_buf):
                return
            full_orig = "".join(item[4] for item in latest_buf)
            full_new = convert_text_between_hkls(full_orig, word_hkl, target_hkl)
            if not full_new or full_new == full_orig:
                return
            # Replace buffer contents with converted chars under target_hkl and mark switched
            self._buffer = [
                (0, 0, False, False, c, target_hkl) for c in full_new
            ]
            self._word_already_switched = True
            self._last_word_info = (full_new, target_hkl, "")
            self._last_auto_converted = (full_orig, full_new, word_hkl, target_hkl, time.time())

        _send_backspaces_fast(len(full_orig))
        time.sleep(0.008)
        _switch_window_layout(hwnd, target_hkl)
        _send_unicode_string_fast(full_new)
        try:
            from sound_effects import play_event_sound
            play_event_sound(self.config, "layout_fix")
        except Exception:
            pass

        logger.info("Live mid-word switched (%s -> %s): %d chars",
                    hkl_to_lang_code(word_hkl), hkl_to_lang_code(target_hkl), len(full_new))

    def _handle_auto_check(self, word: str, word_hkl, trailing_char: str):
        is_excl, hwnd = self._is_excluded_foreground()
        if is_excl:
            return

        layouts = get_installed_layouts()
        all_excluded = self.excluded_words | self._auto_exclude | self._session_cancelled_words
        learned = self._auto_edu if self.auto_education else None

        # 1) Try full word first (handles 'vj;tn'->'может', 'k.,k.'->'люблю', 'e;t'->'уже')
        extra_trail = ""
        res = detect_wrong_layout_conversion(
            word, word_hkl, layouts,
            excluded_words=all_excluded,
            learned_conversions=learned
        )
        # 2) If full word didn't match and ends with punctuation (e.g. 'ghbdtn,'), try stripping trailing punct
        if not res and len(word) >= 3 and word[-1] in (".", ",", ";", ":"):
            base_w = word[:-1]
            res = detect_wrong_layout_conversion(
                base_w, word_hkl, layouts,
                excluded_words=all_excluded,
                learned_conversions=learned
            )
            if res:
                extra_trail = word[-1]

        if not res:
            return

        new_word, target_hkl = res
        # Small pause so the triggering space/punctuation lands cleanly in the target app first
        time.sleep(0.02)

        # Convert trailing punctuation if it was a layout-specific key (not space)
        new_trail = extra_trail + trailing_char
        if not extra_trail and trailing_char != " ":
            conv_t = convert_text_between_hkls(trailing_char, word_hkl, target_hkl)
            if conv_t in (".", ",", "!", "?", ";", ":"):
                new_trail = conv_t

        _send_backspaces(len(word) + 1)
        _switch_window_layout(hwnd, target_hkl)
        _send_unicode_string(new_word + new_trail)
        try:
            from sound_effects import play_event_sound
            play_event_sound(self.config, "layout_fix")
        except Exception:
            pass

        with self._lock:
            self._last_word_info = (new_word, target_hkl, new_trail)
            self._last_auto_converted = (word[:-1] if extra_trail else word, new_word, word_hkl, target_hkl, time.time())

        logger.info("Auto-switched word (%s -> %s): %d chars",
                    hkl_to_lang_code(word_hkl), hkl_to_lang_code(target_hkl), len(new_word))

    def _handle_convert_last_word(self, switch_layout: bool = True):
        # First check if user currently has text selected: if so, convert the selection!
        sel, old_clip = self._copy_selection()
        if sel:
            self._convert_selected_string(sel, old_clip, switch_layout=switch_layout)
            return

        hwnd = user32.GetForegroundWindow()
        with self._lock:
            buf_copy = list(self._buffer)
            last_info = self._last_word_info
            last_auto = self._last_auto_converted

        # Case A: User is still mid-word (hasn't pressed Space yet)
        if buf_copy:
            word = "".join(item[4] for item in buf_copy)
            cur_hkl = buf_copy[-1][5] or get_foreground_hkl()
            target_hkl = self._next_hkl(cur_hkl)
            if not target_hkl or target_hkl == cur_hkl:
                return
            new_word = convert_text_between_hkls(word, cur_hkl, target_hkl)
            _release_modifiers()
            _send_backspaces(len(word))
            if switch_layout:
                _switch_window_layout(hwnd, target_hkl)
            _send_unicode_string(new_word)
            self._record_manual_conversion(word, cur_hkl, target_hkl)
            with self._lock:
                self._buffer.clear()
                self._last_word_info = (new_word, target_hkl, "")
            return

        # Case B: Immediately undoing a recent auto-conversion -> learn word as exception (permanent after 2x)
        if switch_layout and last_auto and (time.time() - last_auto[4]) < 10.0 and last_info and last_info[0] == last_auto[1]:
            orig_word, new_word, orig_hkl, _, _ = last_auto
            trail = last_info[2]
            self._record_undo_exclusion(orig_word, orig_hkl)
            _release_modifiers()
            _send_backspaces(len(new_word) + len(trail))
            _switch_window_layout(hwnd, orig_hkl)
            _send_unicode_string(orig_word + trail)
            with self._lock:
                self._last_word_info = (orig_word, orig_hkl, trail)
                self._last_auto_converted = None
            logger.info("Undid auto-switch for '%s'", orig_word)
            return

        # Case C: Convert the last completed word (even after Space/punctuation!)
        if last_info:
            word, cur_hkl, trail = last_info
            target_hkl = self._next_hkl(cur_hkl)
            if not target_hkl or target_hkl == cur_hkl:
                return
            new_word = convert_text_between_hkls(word, cur_hkl, target_hkl)
            _release_modifiers()
            _send_backspaces(len(word) + len(trail))
            if switch_layout:
                _switch_window_layout(hwnd, target_hkl)
            _send_unicode_string(new_word + trail)
            self._record_manual_conversion(word, cur_hkl, target_hkl)
            with self._lock:
                self._last_word_info = (new_word, target_hkl, trail)

    def _copy_selection(self):
        old_clip = ""
        try:
            old_clip = pyperclip.paste()
        except Exception:
            pass
        marker = "__WHSW_EMPTY__"
        try:
            pyperclip.copy(marker)
        except Exception:
            return None, old_clip

        # Try Ctrl+C first, then Ctrl+Insert fallback if target app didn't respond
        for vk_copy, is_ext in ((0x43, False), (0x2D, True)):
            _send_ctrl_key(vk_copy, is_extended=is_ext)
            for _ in range(7):
                time.sleep(0.02)
                try:
                    sel = pyperclip.paste()
                except Exception:
                    sel = marker
                if sel != marker:
                    if sel:
                        return sel, old_clip
                    break

        try:
            pyperclip.copy(old_clip)
        except Exception:
            pass
        return "", old_clip

    def _convert_selected_string(self, sel: str, old_clip: str, switch_layout: bool = True):
        hwnd = user32.GetForegroundWindow()
        layouts = get_installed_layouts()
        if len(layouts) < 2:
            try:
                pyperclip.copy(old_clip)
            except Exception:
                pass
            return

        # Detect which installed layout best matches the selected text's script
        cur_hkl = get_foreground_hkl() or layouts[0][0]
        cur_script = _lang_script(hkl_to_lang_code(cur_hkl))
        counts = {
            "cyrillic": sum(1 for c in sel.lower() if _is_cyrillic_char(c)),
            "latin": sum(1 for c in sel.lower() if _is_latin_char(c)),
            "greek": sum(1 for c in sel.lower() if _is_greek_char(c)),
            "hebrew": sum(1 for c in sel.lower() if _is_hebrew_char(c)),
            "arabic": sum(1 for c in sel.lower() if _is_arabic_char(c)),
        }
        dom_script, dom_cnt = max(counts.items(), key=lambda kv: kv[1])

        src_hkl = cur_hkl
        if dom_cnt > 0 and cur_script != dom_script:
            for h, code, _ in layouts:
                if _lang_script(code) == dom_script:
                    src_hkl = h
                    break

        target_hkl = self._next_hkl(src_hkl)
        if not target_hkl or target_hkl == src_hkl:
            try:
                pyperclip.copy(old_clip)
            except Exception:
                pass
            return

        converted = convert_text_between_hkls(sel, src_hkl, target_hkl)
        if switch_layout:
            _switch_window_layout(hwnd, target_hkl)
        _replace_selection_text(converted, old_clip, reselect=True)
        logger.info("Converted selected text (%d chars, switch_layout=%s) %s -> %s",
                    len(converted), switch_layout, hkl_to_lang_code(src_hkl), hkl_to_lang_code(target_hkl))

    def _handle_convert_selection(self, switch_layout: bool = True):
        sel, old_clip = self._copy_selection()
        if not sel:
            return
        self._convert_selected_string(sel, old_clip, switch_layout=switch_layout)

    def _handle_change_case(self):
        sel, old_clip = self._copy_selection()
        if sel:
            changed = _cycle_case(sel)
            _replace_selection_text(changed, old_clip, reselect=True)
            with self._lock:
                self._buffer.clear()
                self._last_word_info = (changed, get_foreground_hkl(), "")
            logger.info("Changed case of selected text (%d chars)", len(changed))
            return

        # Fallback: change case of last typed word in buffer (only if nothing was selected)
        with self._lock:
            buf_copy = list(self._buffer)
            last_info = self._last_word_info
        if buf_copy:
            word = "".join(item[4] for item in buf_copy)
            changed = _cycle_case(word)
            _release_modifiers()
            _send_backspaces(len(word))
            _send_unicode_string(changed)
            with self._lock:
                self._buffer.clear()
                self._last_word_info = (changed, buf_copy[-1][5], "")
        elif last_info:
            word, hkl, trail = last_info
            changed = _cycle_case(word)
            _release_modifiers()
            _send_backspaces(len(word) + len(trail))
            _send_unicode_string(changed + trail)
            with self._lock:
                self._last_word_info = (changed, hkl, trail)
