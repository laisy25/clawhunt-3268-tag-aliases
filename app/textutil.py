"""文本折叠：别名、标签名、待归一短语共用一个折叠函数。

为什么必须共用：唯一索引与冲突检查都基于折叠后的 `term_norm`。
如果写别名时折叠一套、归一查询时折叠另一套，就会出现「库里看着不重复、
查询却匹配不到」这类最难查的错。

折叠规则（顺序固定）：
1. Unicode NFKC：全角转半角（ＩＢＭ → IBM、ｱ → ｱ 等），避免「看起来一样」的重复；
2. 去掉首尾空白与首尾标点（用户从微信/Excel 粘贴时常带「、」「，」「"」）；
3. 内部连续空白压成一个空格；
4. 拉丁字母转小写（中文不受影响）。

不做的事情：不做繁简转换、不做拼音归一、不做同义词扩展。
本单的「同义」只承认管理员显式登记的别名，避免 AI 抽取结果被自动改写。
"""

from __future__ import annotations

import re
import unicodedata

_WHITESPACE = re.compile(r"\s+")

# 首尾需要剥掉的标点：中英文常见分隔符、引号、括号、书名号。
_EDGE_PUNCT = (
    " \t\r\n\u3000"
    ".,;:!?/\\|-_*#()[]{}<>\"'`~@&+%=^$"
    "，。；：！？、·…—～“”‘’（）【】《》〈〉「」『』〔〕"
)

_ASCII_WORD = re.compile(r"^[a-z0-9][a-z0-9 ._&'\-]*$")


def fold(text: str | None) -> str:
    """把任意用户输入折成比较用的规范形式；空输入返回空串。"""

    if text is None:
        return ""
    normalized = unicodedata.normalize("NFKC", str(text))
    normalized = _WHITESPACE.sub(" ", normalized).strip()
    normalized = normalized.strip(_EDGE_PUNCT)
    normalized = _WHITESPACE.sub(" ", normalized).strip()
    return normalized.lower()


def display(text: str | None) -> str:
    """存库时保留人可读形式：只做 NFKC 与空白压缩，不转小写、不剥标点。"""

    if text is None:
        return ""
    normalized = unicodedata.normalize("NFKC", str(text))
    return _WHITESPACE.sub(" ", normalized).strip()


def is_ascii_word(term: str) -> bool:
    return bool(_ASCII_WORD.match(term))


def contains_term(haystack: str, term: str) -> bool:
    """在折叠后的短语里找词。

    纯 ASCII 词要求两侧不是字母数字，否则 "car" 会在 "carpet" 里命中；
    中文没有词边界，按子串算命中（这也是中文别名匹配的常规做法）。
    """

    if not term:
        return False
    start = haystack.find(term)
    while start != -1:
        if not is_ascii_word(term):
            return True
        before = haystack[start - 1] if start > 0 else " "
        after_index = start + len(term)
        after = haystack[after_index] if after_index < len(haystack) else " "
        if not before.isalnum() and not after.isalnum():
            return True
        start = haystack.find(term, start + 1)
    return False


def char_length(text: str) -> int:
    """按 Unicode 码点计数（一个汉字 = 1，一个 emoji = 1 个码点）。"""

    return len(text)
