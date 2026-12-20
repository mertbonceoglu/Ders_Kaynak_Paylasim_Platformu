"""
Türkçe & İngilizce Uygunsuz İçerik, Hakaret, Küfür ve Rezerve Kullanıcı Adı Filtresi.

Akademik ve gündelik Türkçe kelimelerde (ör. "hasankasikci", "hassaikai", "okuyarak",
"hesaplayarak", "kampüste", "sıkıştırma", "B şıkkı", "sıktırmak", "kodumun çıktısı",
"PIC programlama", "retarder", "fagot", "Nijerya", "öç") yanlış pozitif üretmemek için:
- Türkçe büyük/küçük harf (İ/i, I/ı) ayrımı ASCII katlamasından önce korunur,
- Tekrarlı harf esnetmeleri yalnızca ilgili harfin doğal uzunluğu korunarak eşleştirilir
  (ör. "yarrak" -> r{2,}, asla tek r'li "-yarak" zarf-fiillerini yakalamaz),
- Kesin/ayırt edici kökler alt-dize olarak (UNAMBIGUOUS_SUBSTRINGS),
- Kısa veya birleşik ad/kelimelerin içinde geçebilen sözcükler yalnızca tam kelime/segment
  olarak (TOKEN_ONLY_WORDS),
- Çok kelimeli kalıplar kelime sınırıyla (BANNED_PHRASES) kontrol edilir.
"""

from itertools import groupby
import re

_TR_LOWER_MAP = str.maketrans({
    'İ': 'i',
    'I': 'ı',
})

_TR_ASCII_MAP = str.maketrans({
    'İ': 'i', 'I': 'i', 'ı': 'i',
    'Ç': 'c', 'ç': 'c',
    'Ğ': 'g', 'ğ': 'g',
    'Ö': 'o', 'ö': 'o',
    'Ş': 's', 'ş': 's',
    'Ü': 'u', 'ü': 'u',
})

_LEET_MAP = str.maketrans({
    '0': 'o',
    '1': 'i',
    '3': 'e',
    '4': 'a',
    '5': 's',
    '7': 't',
    '@': 'a',
    '$': 's',
    '!': 'i',
})

# Türkçe karakterlerle açıkça zararsız olduğu belli olan sözcükler (ASCII katlamasından önce)
SAFE_TURKISH_EXACT_WORDS = {
    'öç',
    'sık', 'sıkı', 'sıkın', 'sıkım', 'sıkış',
    'şık', 'şıkkı', 'şıkkın', 'şıkkım', 'şıktır',
}

# Türkçe şık/seçenek ifadelerinin ASCII yazımları ("B sikki", "C sikkin" vb.)
SAFE_ASCII_OPTION_WORDS = {'sikki', 'sikkin', 'sikkim'}

# Türkçe diakritiklerle doğrulanan masum kökler ("sıktırmak", "şıktır", "sıktığım")
_SAFE_TR_STEM_RE = re.compile(r"(?:sıktır|şıktır|sıktığ)")

# Explicit Turkish 'oç' (stretched) — avoids blocking harmless ASCII initials like 'oc_1903' or 'öç'
_EXPLICIT_OC_RE = re.compile(r"^o+ç+$")

RESERVED_USERNAMES = {
    'admin', 'administrator', 'moderator', 'mod', 'yonetici',
    'superadmin', 'sysadmin', 'system', 'sistem', 'root',
    'destek', 'support', 'yetkili', 'staff', 'official',
    'resmi', 'anonim', 'anonymous', 'guest', 'misafir',
    'null', 'undefined', 'rektor', 'rektorluk', 'dekan', 'dekanlik',
}

RESERVED_USERNAME_SUBSTRINGS = (
    'admin', 'moderator', 'yonetici', 'superadmin', 'sysadmin',
)

# Masum Türkçe/İngilizce kelimelerin veya birleşik ad-soyadların içinde geçmeyen kesin küfür/hakaret kökleri
UNAMBIGUOUS_SUBSTRINGS = (
    # Türkçe
    'orospu', 'oruspu', 'siktir', 'sikeyim', 'sikerim', 'sikiyim',
    'sikecek', 'siktigim', 'hasiktir', 'hassiktir', 'siktirgit',
    'yarrak', 'pezevenk', 'kahpe', 'kaltak', 'fahise',
    'yavsak', 'gotveren', 'gotlek',
    'gerizekali', 'dangalak', 'embesil', 'beyinsiz', 'serefsiz',
    'haysiyetsiz', 'namussuz', 'amkoyim', 'aminakoyim',
    # İngilizce
    'fuck', 'motherfucker', 'bitch', 'asshole', 'bastard', 'whore',
)

# Kısa, sınır-duyarlı veya başka kelimelerin içinde geçebilecek sözcükler —
# yalnızca tam kelime / segment olarak engellenir
TOKEN_ONLY_WORDS = {
    # Türkçe
    'amk', 'aq', 'amq', 'sktr', 'skm',
    'sik', 'siki', 'sikin', 'sikim', 'sikis', 'siker',
    'amina', 'amini',
    'amcik', 'amcigi', 'amciklar',
    'got', 'gotu', 'gotun', 'gotunu', 'gotune', 'gotunden', 'gotten',
    'pic', 'pici', 'picin', 'picler',
    'pust', 'pustlar',
    'yarak', 'yaragi',
    'tasak', 'tasagi', 'tasaklar',
    'tassak', 'tassagi', 'tassaklar',
    'gavat', 'gavatlar',
    'ibne', 'ibneler', 'ipne', 'ipneler',
    'kodugum', 'kodugumun',
    'anani', 'ananin', 'anasini', 'bacini', 'bacisini',
    'salak', 'salaklar', 'salaksin',
    'aptal', 'aptallar', 'aptalsin',
    'malsin', 'ahmak', 'okuz',
    'yavsaklar',
    # İngilizce
    'fck', 'fucking', 'fucked', 'fucker',
    'shit', 'bullshit', 'bitches', 'dick', 'cock',
    'pussy', 'slut', 'sluts', 'cunt', 'cunts',
    'nigger', 'niggers', 'nigga', 'niggas',
    'fag', 'faggot', 'faggots',
    'retarded', 'porno', 'porn', 'wtf', 'stfu',
}

BANNED_PHRASES = (
    'amina koyim',
    'amina koyayim',
    'amina kodumun',
    'amina kodugum',
    'amina kodugumun',
    'amini siktigim',
    'orospu cocugu',
    'ananin ami',
    'siktir git',
)


def _word_to_stretched_pattern(word: str) -> str:
    """Bir kelimenin ardışık harf tekrarlarını doğal uzunluğunu koruyarak regex'e çevirir.

    Ör. 'yarrak' -> 'y+a+r{2,}a+k+' (asla tek 'r' içeren '-yarak' zarf-fiillerini yakalamaz),
        'faggot' -> 'f+a+g{2,}o+t+' (asla 'fagot' enstrümanını yakalamaz).
    """
    parts = []
    for ch, grp in groupby(word):
        count = sum(1 for _ in grp)
        esc = re.escape(ch)
        parts.append(f"{esc}{{{count},}}" if count >= 2 else f"{esc}+")
    return "".join(parts)


_TOKEN_RE = re.compile(r"[A-Za-zÇĞİÖŞÜçğıöşü0-9@$!]+")
_SPACED_LETTERS_RE = re.compile(
    r"(?<![A-Za-zÇĞİÖŞÜçğıöşü0-9])(?:[A-Za-zÇĞİÖŞÜçğıöşü0-9][\s._\-*]+){2,}[A-Za-zÇĞİÖŞÜçğıöşü0-9](?![A-Za-zÇĞİÖŞÜçğıöşü0-9])"
)
_CAMEL_SPLIT_RE = re.compile(r"([a-zçğıöşü])([A-ZÇĞİÖŞÜ])")
_STANDALONE_DIGITS_RE = re.compile(r"(?<![A-Za-zÇĞİÖŞÜçğıöşü])\d{2,}(?![A-Za-zÇĞİÖŞÜçğıöşü])")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")

_UNAMBIGUOUS_RE = re.compile(
    "|".join(_word_to_stretched_pattern(w) for w in UNAMBIGUOUS_SUBSTRINGS)
)
_TOKEN_FULL_RE = re.compile(
    r"^(?:" + "|".join(_word_to_stretched_pattern(w) for w in TOKEN_ONLY_WORDS) + r")$"
)
_BANNED_PHRASE_RES = tuple(
    re.compile(
        r"\b"
        + r"\s+".join(_word_to_stretched_pattern(part) for part in phrase.split())
        + r"\b"
    )
    for phrase in BANNED_PHRASES
)


def _tr_lower(text: str) -> str:
    return text.translate(_TR_LOWER_MAP).lower()


def _neutralize_safe_tr_stems(tr_lower_text: str) -> str:
    def _repl(match: re.Match) -> str:
        val = match.group(0)
        if val == 'sıktığ':
            return 's_ktig'
        return 's_ktir'
    return _SAFE_TR_STEM_RE.sub(_repl, tr_lower_text)


def _fold_tr_ascii(text: str) -> str:
    return _neutralize_safe_tr_stems(_tr_lower(text)).translate(_TR_ASCII_MAP).lower()


def _decode_leetspeak(text: str) -> str:
    return text.translate(_LEET_MAP)


def _matches_unambiguous(candidate: str) -> bool:
    if not candidate or candidate.isdigit():
        return False
    folded = _fold_tr_ascii(candidate)
    if _UNAMBIGUOUS_RE.search(folded):
        return True
    leet = _decode_leetspeak(folded)
    if leet != folded and _UNAMBIGUOUS_RE.search(leet):
        return True
    return False


def _matches_token(candidate: str, allow_acronyms: bool = False) -> bool:
    if not candidate or candidate.isdigit():
        return False
    if allow_acronyms and candidate == 'PIC':
        return False

    tr_low = _tr_lower(candidate)
    if tr_low in SAFE_TURKISH_EXACT_WORDS:
        return False
    if _EXPLICIT_OC_RE.fullmatch(tr_low):
        return True

    folded = _neutralize_safe_tr_stems(tr_low).translate(_TR_ASCII_MAP).lower()
    if folded in SAFE_ASCII_OPTION_WORDS:
        return False

    if _TOKEN_FULL_RE.match(folded) or _UNAMBIGUOUS_RE.search(folded):
        return True

    leet = _decode_leetspeak(folded)
    if leet != folded and (_TOKEN_FULL_RE.match(leet) or _UNAMBIGUOUS_RE.search(leet)):
        return True
    return False


def _matches_phrase(text: str) -> bool:
    folded = _fold_tr_ascii(text)
    leet = _decode_leetspeak(folded)
    variants = (folded, leet) if leet != folded else (folded,)
    for variant in variants:
        normalized = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]+", " ", variant)).strip()
        if not normalized:
            continue
        for pattern in _BANNED_PHRASE_RES:
            if pattern.search(normalized):
                return True
    return False


def validate_username_content(username: str) -> tuple[bool, str | None]:
    """Kullanıcı adında rezerve sistem adları ve uygunsuz ifadeleri denetler."""
    if not username:
        return True, None

    folded_full = _fold_tr_ascii(username)
    leet_full = _decode_leetspeak(folded_full)
    stripped_raw = _NON_ALNUM_RE.sub("", folded_full)
    stripped_leet = _NON_ALNUM_RE.sub("", leet_full)

    # 1. Rezerve kullanıcı adları (tam eşleşme ve alt-dize)
    if (
        stripped_raw in RESERVED_USERNAMES
        or stripped_leet in RESERVED_USERNAMES
        or any(sub in stripped_raw or sub in stripped_leet for sub in RESERVED_USERNAME_SUBSTRINGS)
    ):
        return False, 'Bu kullanıcı adı sistem tarafından ayrılmıştır. Lütfen farklı bir kullanıcı adı seçiniz.'

    # 2. Ayraçsız bütün kontrolü (ör. a.m.k, s_i_k_t_i_r, o.r.o.s.p.u)
    # Bağımsız çok haneli sayı parçaları (ör. g_07'deki plaka kodu "07") harf gibi birleştirilmez
    no_standalone_nums = _STANDALONE_DIGITS_RE.sub("", username)
    folded_compact = _fold_tr_ascii(no_standalone_nums)
    compact_raw = _NON_ALNUM_RE.sub("", folded_compact)
    compact_leet = _NON_ALNUM_RE.sub("", _decode_leetspeak(folded_compact))

    if (
        _matches_unambiguous(compact_raw)
        or _matches_unambiguous(compact_leet)
        or _TOKEN_FULL_RE.match(compact_raw)
        or (compact_leet != compact_raw and _TOKEN_FULL_RE.match(compact_leet))
    ):
        return False, 'Bu kullanıcı adı uygunsuz ifadeler içerdiği için kullanılamaz. Lütfen farklı bir kullanıcı adı seçiniz.'

    # 3. Harf-harf ayrılmış atlatma kontrolü (ör. a.m.k_test, s_i_k_42, p.i.c_user)
    for match in _SPACED_LETTERS_RE.finditer(username):
        compact = re.sub(r"[\s._\-*]+", "", match.group(0))
        if _matches_token(compact):
            return False, 'Bu kullanıcı adı uygunsuz ifadeler içerdiği için kullanılamaz. Lütfen farklı bir kullanıcı adı seçiniz.'

    # 4. Segment kontrolü ('.', '_', rakamlar ve camelCase sınırları üzerinden)
    camel_split = _CAMEL_SPLIT_RE.sub(r"\1 \2", username)
    alpha_segments = [
        seg for seg in re.split(r"[^A-Za-zÇĞİÖŞÜçğıöşü]+", camel_split) if seg
    ]
    mixed_segments = [
        seg for seg in re.split(r"[._\s]+", camel_split) if seg
    ]
    for seg in alpha_segments + mixed_segments:
        if _matches_token(seg):
            return False, 'Bu kullanıcı adı uygunsuz ifadeler içerdiği için kullanılamaz. Lütfen farklı bir kullanıcı adı seçiniz.'

    return True, None


def validate_text_content(text: str, field_label: str = 'İçerik') -> tuple[bool, str | None]:
    """Yorum, rumuz ve istek metinlerinde uygunsuz veya hakaret içeren ifadeleri denetler."""
    if not text or not text.strip():
        return True, None

    err_msg = (
        f'{field_label} uygunsuz veya hakaret içeren ifadeler barındıramaz. '
        'Lütfen topluluk kurallarına uygun bir dil kullanınız.'
    )
    has_lower = any(ch.islower() for ch in text)

    # 1. Kelime token kontrolü
    for token in _TOKEN_RE.findall(text):
        if _matches_token(token, allow_acronyms=has_lower):
            return False, err_msg

    # 2. Çok kelimeli yasaklı kalıplar
    if _matches_phrase(text):
        return False, err_msg

    # 3. Harf-harf ayrılmış atlatma tespiti (ör. "s i k t i r", "a.m.k", "p.i.ç")
    for match in _SPACED_LETTERS_RE.finditer(text):
        compact = re.sub(r"[\s._\-*]+", "", match.group(0))
        if _matches_token(compact, allow_acronyms=False):
            return False, err_msg

    return True, None
