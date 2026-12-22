#!/usr/bin/env python3
r"""Find and replace what identifies people and organizations in an Office file.

    office_anonymize.py check INPUT [--dictionary RULES.json]
    office_anonymize.py apply INPUT OUTPUT [--dictionary RULES.json]

Works on .docx/.xlsx/.pptx, their macro and template variants, and .vsdx, whichever skill it is run from.

Without a dictionary `apply` clears what is safe to clear in any file:
  * author, last editor, company and manager in the document properties;
  * sensitivity labels, the people and the place in SharePoint, IDs of documents, content types and user accounts;
  * network printer names, the login in saved paths, the preview picture of the first page, comments of the ZIP archive.

Names in the text are replaced only by the dictionary. It is a JSON file that the user or the agent writes for the
task at hand. There is no built-in and no default dictionary:

    {"replace": [{"find": "Jane Roe", "replace": "Person 1", "word": true},
                 {"regex": "(?i)\\bacme(?=\\.com)", "replace": "example"}],
     "allow": ["info@vendor.com"]}

  find / regex   what to replace. In `find` a space also matches a no-break space or a line break.
  replace        the pseudonym. `regex` rules may use groups: "\\1".
  word           true: not inside a longer word.             ignore_case    default: true for find, false for regex.
  case           "preserve": copy the case of the found word. paths          list of file patterns the rule is for.
Rules run in the order of the list, so put longer names first. Inflected forms and other spellings (a login, a
transliteration, the reading of a Japanese name) need rules of their own. Give each name its own pseudonym. `allow`
lists exact values that `check` must not report.

The dictionary changes text, comments, tracked changes, headers, field codes, links, sheet and range names, formulas and
descriptive attributes. It finds a name that the file writes with escapes (%20, _x000a_, a soft hyphen) or divides
between runs. It never changes the markup, fonts, built-in styles, function names or keywords. A replacement that would
leave an invalid file (a sheet name over 31 characters, two equal names) is refused and nothing is written.

`check` prints a JSON report to stdout, and `apply` the same report about OUTPUT:
  findings   [{kind, part, value}]. `value` can hold a real name, so do not log the report. Kinds that end with "?" need
             a decision: `name?` (common Russian and Western first names) and `phone?` are guesses, `dictionary?` is a
             word of the dictionary in a place that cannot be changed here, such as the name of a macro, a namespace or
             a number in a cell. Change it in Office or list the value in `allow`.
  look_at    counts of pictures, macros, queries of Power Query, embedded objects and signatures. No rule can read them
             completely, a person has to. A signature is no longer valid after a change.
  warnings   for example that git does not ignore the dictionary.

Exit codes:
    0    nothing found
    1    generic failure
    2    usage error or an invalid dictionary
    3    encrypted, legacy, binary, damaged or too large file: not inspected, never reported as clean
    5    a replacement would make the file invalid
    6    refused: INPUT and OUTPUT are the same file
    10   findings are left (`apply` has written OUTPUT, but it is not anonymous yet)
    11   INPUT or the dictionary not found
    12   nothing found, but look_at lists parts that a person has to look at

Replication: this file is byte-identical across the three OOXML office skills (`skills/docx/scripts/`, `…/xlsx/…`,
`…/pptx/…`). docx is the master copy. Standard library only.
"""
from __future__ import annotations

import argparse
import base64
import binascii
from collections import Counter
import fnmatch
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import zipfile
from pathlib import Path
from typing import NamedTuple
from urllib.parse import quote, unquote
from xml.parsers import expat

from _errors import add_json_errors_argument, install_human_channel, report_error, write_json_stdout
from office._encryption import EncryptedFileError, assert_not_encrypted

# === shared core: begin ===

OFFICE = (".docx", ".docm", ".dotx", ".dotm", ".xlsx", ".xlsm", ".xltx", ".xltm", ".xlsb",
          ".pptx", ".pptm", ".potx", ".potm", ".ppsx", ".ppsm", ".vsdx", ".vsdm")
MAX_DEPTH = 8
MAX_UNPACKED = 1 << 30
MAX_XML = 1 << 27  # One part takes about 30 times its size in memory.
LIMITS = {"packages": 1000, "shapes": 20000}
# Names that already are pseudonyms. Results of dictionary rules count as well.
PSEUDONYM = re.compile(r"^(?:Сотрудник|Пользователь|Автор|Рецензент|Employee|Person|User|Author|Reviewer) \d+$")


class Nesting:
    """How deep a package lies in others, and what all of them took together."""

    def __init__(self, depth=0, spent=None, kind="packages"):
        self.depth, self.spent, self.kind = depth, spent or Counter(), kind

    def inside(self, kind="packages"):
        return Nesting(self.depth + 1, self.spent, kind)


class UnreadablePackage(ValueError):
    """A file cannot be inspected completely. Do not copy its contents into the error."""


class BadReplacement(ValueError):
    """A replacement would leave a file that Office cannot open. The message never quotes the original text."""


# --- dictionary ---------------------------------------------------------------------------------------------------

def cased(found, replacement):
    """Keep the case of the found word: all capitals, a capital first letter or all lower case."""
    if found.isupper():
        return replacement.upper()
    if found[:1].isupper():
        return replacement[:1].upper() + replacement[1:]
    return replacement.lower()


def fold(text):
    """The text for a search that ignores case, at least as tolerant as the one in regular expressions."""
    return text.casefold().replace("\u0307", "").replace("\u0131", "i")


class Rule(NamedTuple):
    pattern: re.Pattern
    replace: str
    keep_case: bool
    is_regex: bool
    paths: tuple
    literal: str
    needle: str

    def fill(self, m):
        if not m[0]:
            return ""  # A lookahead can match between two characters, where there is nothing to replace.
        value = m.expand(self.replace) if self.is_regex else self.replace
        return cased(m.group(0), value) if self.keep_case else value

    def sub(self, value):
        return self.pattern.sub(self.fill, value)

    @property
    def contextual(self):
        """The match depends on where the text starts or ends, so texts cannot be joined to look for it."""
        return self.is_regex and bool(re.search(r"\\[AZzB]|[\^$]|\(\?<?[=!]", self.pattern.pattern))


FIELDS = {"find", "regex", "replace", "word", "ignore_case", "case", "paths", "note"}


def rule(item, number):
    """One dictionary entry. A misspelled key must not silently leave a name in the document."""
    if not isinstance(item, dict) or not isinstance(item.get("replace"), str) or ("find" in item) == ("regex" in item):
        raise ValueError(f"dictionary rule {number}: needs `replace` and either `find` or `regex`")
    if set(item) - FIELDS:
        raise ValueError(f"dictionary rule {number}: unknown keys, allowed are {', '.join(sorted(FIELDS))}")
    if item.get("case", "preserve") != "preserve":
        raise ValueError(f"dictionary rule {number}: `case` accepts only \"preserve\"")
    scope = item.get("paths", [])
    if not isinstance(scope, list) or not all(isinstance(p, str) for p in scope):
        raise ValueError(f"dictionary rule {number}: `paths` is a list of patterns")
    if not all(isinstance(item.get(flag, True), bool) for flag in ("word", "ignore_case")):
        raise ValueError(f"dictionary rule {number}: `word` and `ignore_case` are true or false")
    is_regex = "regex" in item
    source = item["regex"] if is_regex else item["find"]
    if not isinstance(source, str) or not source.strip():
        raise ValueError(f"dictionary rule {number}: empty search text")
    # A name copied from a file name can have its letters in two parts. The text is read without such parts, too.
    source = unicodedata.normalize("NFC", source)
    if not is_regex:
        source = literal = MARKED.sub(marked, source)
    if not is_regex:
        # One space also finds a no-break space, a line break or several spaces.
        source = re.sub(r"(?:\\?\s)+", lambda _: r"\s+", re.escape(source))
        if item.get("word"):
            source = rf"(?<!\w){source}(?!\w)"
    try:
        pattern = re.compile(source, re.IGNORECASE if item.get("ignore_case", not is_regex) else 0)
        if is_regex:
            re.sub(pattern, item["replace"], "")
    except (re.error, IndexError, OverflowError, RecursionError):
        raise ValueError(f"dictionary rule {number}: invalid regular expression") from None
    if pattern.search(""):
        raise ValueError(f"dictionary rule {number}: matches empty text")
    scope = tuple(unicodedata.normalize("NFC", p) for p in scope)
    literal = "" if is_regex else literal
    needle = max(fold(literal).split(), key=len, default="")
    return Rule(pattern, item["replace"], item.get("case") == "preserve", is_regex, scope, literal, needle)


def matching(rules, texts):
    """The rules that match in one of the texts. The longest word of a rule is looked for first, which is quicker."""
    folded = "\0".join(map(fold, texts))
    return [r for r in rules if r.needle in folded and any(r.pattern.search(t) for t in texts)]


class Dictionary:
    """Ordered replacements. A rule with `paths` applies only to files whose path matches one of the patterns."""

    def __init__(self, data=None):
        data = {} if data is None else data
        if (not isinstance(data, dict) or set(data) - {"replace", "allow", "note", "schema_version"}
                or not all(isinstance(data.get(key, []), list) for key in ("replace", "allow"))
                or not all(isinstance(value, str) for value in data.get("allow", []))):
            raise ValueError('the dictionary is an object with the lists "replace" (rules) and "allow" (texts)')
        self.fingerprint = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).digest()
        self.allow = set(data.get("allow", []))
        self.rules = [rule(item, n) for n, item in enumerate(data.get("replace", []), 1)]
        self.results = {r.replace for r in self.rules if not r.is_regex}

    def active(self, paths):
        paths = tuple(unicodedata.normalize("NFC", p) for p in paths)
        return [r for r in self.rules
                if not r.paths or any(fnmatch.fnmatch(p, pattern) for p in paths for pattern in r.paths)]

    def text(self, value, paths=()):
        return Change(self.active(paths))(value)

    def pseudonym(self, name):
        return bool(PSEUDONYM.match(name)) or name in self.results


# --- replacement --------------------------------------------------------------------------------------------------

# A name can be written with escapes: a line break in Excel is _x000a_, a space in a link is %20, a word may hold soft
# hyphens, stress marks or letters made of two characters. Each pattern finds the source of one readable character.
HEX = re.compile(r"_x([0-9A-Fa-f]{4})_")
HIDDEN = "\u00ad\u200b-\u200d\u2060\ufeff"
MARKED = re.compile(rf"([^\u0300-\u036f{HIDDEN}])[\u0300-\u036f{HIDDEN}]+")
BYTE = "%[89ABab][0-9A-Fa-f]"
PERCENT = re.compile(rf"%[0-7][0-9A-Fa-f]|%[CDcd][0-9A-Fa-f]{BYTE}|%[Ee][0-9A-Fa-f](?:{BYTE}){{2}}|%[Ff][0-7](?:{BYTE}){{3}}")
# A link in a text. The space after it, a quotation mark or a bracket of the markup ends it.
LINK = re.compile(r"""(?:(?:https?|ftp|file)://|mailto:)[^\s"<>]*""", re.I)


def hexed(m):
    return chr(int(m[1], 16))


def marked(m):
    return unicodedata.normalize("NFC", re.sub(f"[{HIDDEN}]", "", m[0]))[0]


def percent(m):
    try:
        return unquote(m[0], errors="strict")
    except UnicodeDecodeError:
        return m[0]


def readable(text):
    """The text as a person sees it, then the same text with its links decoded."""
    if "_x" in text:
        text = HEX.sub(hexed, text)
    if not text.isascii():
        text = MARKED.sub(marked, text)
    out = [text]
    if "%" in text:
        out.append(PERCENT.sub(percent, text))
    if "?" in text and "+" in text:
        out.append(out[-1].replace("+", " "))
    return out


def spellings(text):
    """More ways to write a name, for the last look at the result: doubled quotes and backslashes, \\u0041 in JSON,
    links in a Windows code page, words joined to an internal name."""
    out = readable(text)
    plain = out[-1]
    for pair in ("''", '""', "\\\\", "&&"):
        plain = plain.replace(pair, pair[0])
    if "\\u" in plain:
        plain = re.sub(r"\\u([0-9A-Fa-f]{4})", hexed, plain)
    out += [plain, plain.replace("_", " ")]
    if "%" in text:
        out.append(unquote(text, "cp1251"))
    return list(dict.fromkeys(out))


def decoded(plain, sources, pattern, convert):
    """Put one readable character in place of each match and remember how the file writes it."""
    chars, its, last = [], [], 0
    for m in pattern.finditer(plain):
        c = convert(m)
        if len(c) != 1:
            continue
        chars += [plain[last:m.start()], c]
        its += sources[last:m.start()]
        its.append(tuple(piece for source in sources[m.start():m.end()] for piece in source))
        last = m.end()
    return "".join(chars) + plain[last:], its + sources[last:]


class Change:
    """The replacements of a dictionary. Every character that no rule matches keeps its own spelling in the file."""

    def __init__(self, rules):
        self.rules = rules

    def __call__(self, value):
        return self.pieces([(0, value)]).get(0, value)

    def pieces(self, pieces, rank=lambda owner: 0):
        """New texts of the owners in (owner, text) pieces that are read as one text, or {} without a match. The first
        owner of the lowest rank gets the replacement. The owner None marks a break between the texts."""
        plain = "".join(text for _, text in pieces)
        if not matching(self.rules, readable(plain)):
            return {}
        internal = "_x0020_" in plain and not re.search(r"\s", plain)  # A name such as Client_x0020_Type.
        # The source of each character: what the file has in its place, by owner.
        sources = [((owner, c),) for owner, text in pieces for c in text]
        for pattern, convert in (HEX, hexed), (MARKED, marked), (PERCENT, percent):
            plain, sources = decoded(plain, sources, pattern, convert)
        inside = [False] * len(plain)
        for link in LINK.finditer(plain):
            inside[link.start():link.end()] = [True] * len(link[0])
            query = plain.find("?", link.start(), link.end())
            if query >= 0:  # There a plus stands for a space.
                plain = plain[:query] + "".join(" " if c == "+" and len(source) == 1 else c for c, source in
                                                zip(plain[query:link.end()], sources[query:link.end()])) + plain[link.end():]
        for r in self.rules:
            chars, its, links, last = [], [], [], 0
            for m in r.pattern.finditer(plain):
                new = r.fill(m)
                if new == m[0]:
                    continue
                here = slice(last, m.start())
                span = sources[m.start():m.end()]
                owner = min((k for source in span for k, _ in source if k is not None), key=rank, default=None)
                escaped = any(source[0][1] == "%" and len(source) > 1 or source[0][1] == "+" and c == " "
                              for source, c in zip(span, m[0]))
                chars += [plain[here], new]
                its += sources[here] + [((owner, self.spelled(c, internal, escaped, inside[m.start()])),) for c in new]
                links += inside[here] + [inside[m.start()]] * len(new)
                last = m.end()
            if last:
                plain, sources, inside = "".join(chars) + plain[last:], its + sources[last:], links + inside[last:]
        out = {owner: [] for owner, _ in pieces if owner is not None}
        for source in sources:
            for owner, text in source:
                if owner is not None:
                    out[owner].append(text)
        return {owner: "".join(texts) for owner, texts in out.items()}

    @staticmethod
    def spelled(c, internal, escaped, link):
        """A new character, written the way the replaced name was written."""
        if escaped:
            return quote(c, safe="@:/")
        if link:
            return quote(c) if c in ' "<>\\^`{|}%' else c
        return f"_x{ord(c):04x}_" if internal and not c.isalnum() and c not in "_.-" else c


# --- XML parts ----------------------------------------------------------------------------------------------------

TOKEN = re.compile(r"""<!--(?P<comment>.*?)-->|<!\[CDATA\[(?P<cdata>.*?)\]\]>|<\?.*?\?>|(?P<doctype><!DOCTYPE[^\[>]*>)"""
                   r"""|</(?P<close>[^\s>]+)\s*>|<(?P<open>[^\s/<>!?"'=]+)(?P<attrs>[^>"']*(?:(?:"[^"]*"|'[^']*')[^>"']*)*)>"""
                   r"""|(?P<text>[^<]+)""", re.S)
ATTRIBUTE = re.compile(r"""(?<=\s)([^\s=/"'<>]+)(\s*=\s*)("[^"]*"|'[^']*')""", re.S)
ENTITY = re.compile(r"&(?:#[xX]([0-9a-fA-F]{1,8})|#([0-9]{1,8})|(amp|lt|gt|quot|apos));")
NAMED = {"amp": "&", "lt": "<", "gt": ">", "quot": '"', "apos": "'"}
CODES = {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&apos;",
         "\r": "&#13;", "\n": "&#10;", "\t": "&#9;"}


def decode(raw):
    """The characters an XML parser would report."""
    if "\r" in raw:
        raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    if "&" not in raw:
        return raw

    def one(m):
        if m[3]:
            return NAMED[m[3]]
        code = int(m[1], 16) if m[1] else int(m[2])
        return chr(code) if code < 0x110000 else m[0]
    return ENTITY.sub(one, raw)


def encode(value, special="&<>\r"):
    return "".join(CODES[c] if c in special else c for c in value)


def local(name):
    return name.rpartition(":")[2]


# Text split between runs is joined inside the nearest of these elements: a paragraph, a shared string, a comment,
# a Visio or an SVG text, a line in the old drawings of Excel. The reading aid of East Asian text is a text of its own.
CONTAINERS = {"p", "si", "is", "text", "Text", "div", "rPh", "rt"}
WHOLE = {"text", "Text", "div"}  # All text inside counts, whatever element holds it.
RUN_TEXT = {"t", "delText"}
FIELD_TEXT = {"instrText", "delInstrText"}
CHANGES = {"ins": "inserted", "moveTo": "inserted", "del": "deleted", "moveFrom": "deleted"}
BREAKS = {"tab": "\n", "br": "\n", "cr": "\n", "ptab": "\n", "noBreakHyphen": "-"}
FORMULAS = {"f", "formula", "formula1", "formula2", "definedName", "calculatedColumnFormula", "totalsRowFormula",
            "FmlaLink", "FmlaRange", "FmlaPict", "FmlaTxbx"}
HEADERS = {"oddHeader", "oddFooter", "evenHeader", "evenFooter", "firstHeader", "firstFooter"}
# Text that is a keyword, a position, a digest or packed data, never words of the author.
MACHINE_TEXT = {"align", "posOffset", "pctPosHOffset", "pctPosVOffset", "pctWidth", "pctHeight", "fldData", "binData",
                "ObjectType", "Anchor", "TextHAlign", "TextVAlign", "Row", "Column", "DigestValue", "SignatureValue",
                "X509Certificate", "i1", "i2", "i4", "i8", "r4", "r8", "bool", "filetime", "clsid", "blob", "FmlaMacro",
                "col", "colOff", "row", "rowOff", "tableStyleId"}
# Attributes that name parts, cells, namespaces, macros, styles of drawing or schema versions.
MACHINE_ATTRIBUTES = {"Ignorable", "Requires", "ProcessContent", "MustUnderstand", "PreserveAttributes",
                      "PreserveElements", "uri", "r", "ref", "sqref", "spans", "activeCell", "topLeftCell",
                      "clsid", "classid", "progId", "ProgID", "xpath", "prefixMappings", "initials", "space", "lang",
                      "schemaLocation", "targetNamespace", "namespace", "itemID", "fmtid", "fmla", "eqn", "path", "points",
                      "position", "xrange", "yrange", "adj", "polar", "coordsize", "coordorigin", "from", "to", "macro",
                      "gfxdata", "imageMso", "idMso", "onAction", "onLoad", "codeName", "N", "T", "U", "Initials"}
# Elements whose attributes list built-in names of Office.
MACHINE_ELEMENTS = {"gd", "compatSetting", "lsdException", "docPartGallery"}
FORMULA_ATTRIBUTES = {"textlink", "refersTo", "formula", "fmlaLink", "fmlaRange", "fmlaPict", "fmlaTxbx"}
# Attributes that hold words of the author even when the value looks like a keyword.
WORDS = {"author", "name", "displayName", "userName", "userId", "descr", "title", "tooltip", "display", "sheet",
         "caption", "uniqueName", "displayText", "styleId", "sourceName", "text", "prompt", "promptTitle", "error",
         "errorTitle", "Name", "NameU", "url", "href", "Target", "value", "V", "refreshedBy", "user", "description",
         "comment", "alt", "string", "command", "connection", "docLocation", "label", "screentip", "supertip", "dataCaption",
         "grandTotalCaption", "errorCaption", "missingCaption", "rowHeaderCaption", "colHeaderCaption"}
WORD_VALUES = {"alias", "tag", "name", "pStyle", "rStyle", "tblStyle", "basedOn", "next", "link", "styleLink",
               "numStyleLink", "docVar", "aliases", "docPart", "statusText", "helpText", "listEntry", "default",
               "filter", "customFilter", "sheetName", "inputCells", "mailSubject", "query", "connectString",
               "addressFieldName", "mappedName"}
WORD_PAIRS = {("s", "v"), ("item", "n"), ("pageField", "cap")}
KEYWORD = re.compile(r"(?:[a-z][A-Za-z0-9]*|[a-z]{2,3}(?:-[A-Za-z0-9]+)+|[-+\d.,:%#]*|#?[0-9A-Fa-f]{6,8}"
                     r"|\{[0-9A-Fa-f-]{36}\}|(?:https?|urn):/{0,2}(?:schemas\.|purl\.oclc\.org/ooxml|microsoft-)\S*)\Z")
BUILT_IN = re.compile(r"(?:Table|Pivot|Slicer|TimeSlicer)Style(?:Light|Medium|Dark|Other)\d+\Z")
CELL = re.compile(r"[A-Za-z]{1,3}\d{1,7}\Z|(?:TRUE|FALSE)\Z")
IDENTIFIERS = {("definedName", "name"), ("table", "name"), ("table", "displayName"), ("worksheetSource", "name"),
               ("bookmarkStart", "name"), ("hyperlink", "anchor"), ("slicerCacheDefinition", "name"), ("slicer", "cache"),
               ("timelineCacheDefinition", "name"), ("timeline", "cache")}
# Names of fonts, and the common ones that a rule for a person or a place would hit.
FONTS = {"ascii", "hAnsi", "cs", "eastAsia", "typeface", "script", "font", "face"}
FONT_PAIRS = {("font", "name"), ("altName", "val"), ("rFont", "val")}
COMMON_FONT = re.compile(r"(?:Times New Roman|Georgia|Lucida|Courier|Franklin|Gill Sans|Bernard|Baskerville|Candara|Victorian)\b")
# Built-in styles of Word and Excel, without spaces and in lower case. Under another name they stop being built-in.
STYLE_NAMES = {"pStyle", "rStyle", "tblStyle", "basedOn", "next", "link", "name", "styleLink", "numStyleLink"}
BUILT_IN_STYLE = re.compile(
    r"(?:(?:heading|toc|index|bodytext|bodytextindent|bodytextfirstindent|list|listbullet|listnumber|listcontinue|accent|"
    r"(?:light|medium|dark|colorful)(?:grid|list|shading)|(?:grid|list|plain)table|table(?:simple|classic|colorful|columns|"
    r"grid|list|3deffects))\d*(?:light|dark|colorful)?(?:-?accent\d)?|normal|normal(?:web|indent|table)|title|subtitle|strong|"
    r"emphasis|(?:intense|subtle)(?:emphasis|quote|reference)|quote|caption|signature|salutation|closing|date|header|footer|"
    r"hyperlink|followedhyperlink|plaintext|blocktext|macrotext|messageheader|noteheading|bibliography|booktitle|nospacing|"
    r"placeholdertext|revision|envelope(?:address|return)|(?:footnote|endnote|annotation|comment)(?:text|reference|subject)|"
    r"(?:line|page)number|tableof(?:figures|authorities)|toaheading|balloontext|documentmap|emailsignature|html\w+|mention|"
    r"unresolvedmention|smarthyperlink|hashtag|listparagraph|nolist|defaultparagraphfont|table(?:contemporary|elegant|"
    r"professional|subtle\d|web\d|theme)|tabelgrid|currency|percent|comma|good|bad|neutral|input|output|calculation|checkcell|"
    r"linkedcell|note|explanatorytext|warningtext|total)(?:char)?\Z")
# Elements that name a person in the attribute `name`.
PERSON = {"cmAuthor", "author", "chgData", "userInfo", "AuthorEntry"}
# Values that cannot hold a name: very short numbers, colours and revision numbers, GUIDs, schemas of Office.
EMPTY = re.compile(r"[-+\d.,:%# ]{0,3}\Z|(?=[A-F]*\d)(?:[0-9A-F]{6}|[0-9A-F]{8})\Z|\{?[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-"
                   r"[0-9A-Fa-f]{12}\}?\Z|https?://(?:schemas\.(?:microsoft|openxmlformats)\.com|www\.w3\.org|purl\.org|"
                   r"purl\.oclc\.org)/|urn:schemas-microsoft-com:|\$?[A-Z]{1,3}\$?\d{1,7}(?::\$?[A-Z]{1,3}\$?\d{1,7})?\Z")
# Keywords of Office that are also names of people: families of fonts, colours, kinds of breaks.
OFFICE_WORDS = set("""roman swiss modern script decorative page column black white brown green gray grey red blue yellow orange
    pink gold silver violet purple olive navy teal coral salmon tan lime aqua maroon magenta cyan art""".split())
NUMBER = re.compile(r"\s*[-+]?[\d.]+(?:[eE][-+]?\d+)?\s*\Z")
PACKED = re.compile(r"[A-Za-z0-9+/\s]{24,}(?:=\s*){0,2}\Z")
FUNCTION = r"[^\W\d][\w.\\]*(?=\()"
FORMULA_TOKEN = re.compile(rf"""(?P<string>"(?:[^"]|"")*")|(?P<quoted>'(?:[^']|'')*')|(?P<sheet>(?<![\w.])(?:\[\d+\])?"""
                           rf"""[\w.]+(?::[\w.]+)?)(?=!)|(?P<bracket>\[(?:'.|[^\[\]'])*\])|(?<![\w.\\])(?:"""
                           rf"""(?P<function>{FUNCTION})|(?P<name>[^\W\d][\w.\\]*))""", re.S)
# What Excel reads as an address, in both styles, or as a value. A sheet with such a name needs quotation marks.
ADDRESS = re.compile(r"(?:[A-Z]{1,3}\d{1,7}|R\d*(?:C\d*)?|C\d*|TRUE|FALSE)\Z", re.I)
PLACE = re.compile(r"""#?(?:'(?:[^']|'')+'|[^'"!\s]+)!\$?[A-Za-z]{1,3}(?:\$?\d+(?::\$?[A-Za-z]{1,3}\$?\d+)?)?\Z""")
MAX_STRING = 255  # The longest text that Excel accepts in a formula.
FIELD_TOKEN = re.compile(r'''"(?P<text>(?:[^"\\]|\\.)*)"|(?P<switch>\\\*\s*\w+|\\[@#]\s*(?:"[^"]*"|\S+)|\\\S+)'''
                         r'''|(?P<name>[^\s"\\]+(?:\s+[^\s"\\]+)*)''', re.S)
# Fields whose first argument is the name of a bookmark or a sequence.
BOOKMARK_FIELDS = {"REF", "PAGEREF", "NOTEREF", "SET", "ASK", "SEQ", "GOTOBUTTON"}
FIELDS_OF_WORD = set("""
    ADDIN ADDRESSBLOCK ADVANCE ASK AUTHOR AUTONUM AUTONUMLGL AUTONUMOUT AUTOTEXT AUTOTEXTLIST BARCODE BIBLIOGRAPHY
    BIDIOUTLINE CITATION COMMENTS COMPARE CONTROL CREATEDATE DATABASE DATE DDE DDEAUTO DISPLAYBARCODE DOCPROPERTY
    DOCVARIABLE EDITTIME EMBED EQ FILENAME FILESIZE FILLIN FORMCHECKBOX FORMDROPDOWN FORMTEXT GLOSSARY GOTOBUTTON
    GREETINGLINE HTMLCONTROL HYPERLINK IF IMPORT INCLUDE INCLUDEPICTURE INCLUDETEXT INDEX INFO KEYWORDS LASTSAVEDBY LINK
    LISTNUM MACROBUTTON MERGEBARCODE MERGEFIELD MERGEREC MERGESEQ NEXT NEXTIF NOTEREF NUMCHARS NUMPAGES NUMWORDS PAGE
    PAGEREF PRINT PRINTDATE PRIVATE QUOTE RD REF REVNUM SAVEDATE SECTION SECTIONPAGES SEQ SET SHAPE SKIPIF STYLEREF
    SUBJECT SYMBOL TA TC TEMPLATE TIME TITLE TOA TOC USERADDRESS USERINITIALS USERNAME XE""".split())
HEADER_TOKEN = re.compile(r"""(?P<gap>&[LCRPNDTAFGZlcrpndtafgz])|(?P<style>&(?:"[^"]*"|\d+|K(?:[0-9A-Fa-f]{6}|\d\d[+-]\d{3})|"""
                          r"""[^&]))|(?P<text>(?:[^&]|&&)+|&)""", re.S)


def identifier(old, new, cells=True):
    """Names of cell ranges, tables and bookmarks have no spaces and are not addresses, such as Org1. The same change is
    made where they are used."""
    if new == old:
        return new
    new = re.sub(r"[^\w.\\]", "_", new)
    return "_" + new if not re.match(r"[^\W\d]", new) or cells and ADDRESS.match(new) else new


def sheets(book, names):
    """Names of sheets as a formula writes them: Plan, 'Plan 1', '[2]Plan 1:Plan 5'."""
    names = [n or "_" for n in names]
    text = book + ":".join(names)
    if all(re.fullmatch(r"[^\W\d][\w.]*", n) and not ADDRESS.match(n) for n in names):
        return text
    return "'" + text.replace("'", "''") + "'"


def anchor(value, change, cells=True):
    """A place in this file: 'Sheet 1'!A1, #Sheet!A1, the name of a range or a bookmark."""
    sign = "#" if value.startswith("#") else ""
    rest = value[len(sign):]
    sheet = re.match(r"[^'!]+(?=!)", rest)
    if sheet:
        new = change(sheet[0])
        return value if new == sheet[0] else sign + sheets("", [new]) + rest[sheet.end():]
    if "!" in rest:
        return sign + formula(rest, change)
    new = change(rest)
    return sign + (identifier(rest, new, cells) if re.fullmatch(r"[\w.]+", rest) else new)


def formula(value, change, macros=False):
    """Replace names in the strings, sheets, columns and ranges of a formula and keep its functions."""
    def one(m):
        kind, token = m.lastgroup, m[0]
        if kind == "name":
            return token if CELL.match(token) else identifier(token, change(token))
        if kind == "function":
            # Built-in functions are stored in capitals. Another one is a LAMBDA with a name, or code of a macro.
            own = not token.isascii() or token.upper() != token != token.lower()
            return identifier(token, change(token)) if own and not macros and not token.startswith("_xl") else token
        if kind == "sheet":
            book, names = re.match(r"(\[\d+\])?(.*)", token, re.S).groups("")
            first, _, second = names.partition(":")
            cell = first + ":" if second and (ADDRESS.match(first) or first.isdigit()) else ""  # A1:Plan!B2
            old = [second] if cell else names.split(":")
            new = [change(n) for n in old]
            return token if new == old else cell + sheets(book, new)
        if kind == "bracket":
            if token.startswith("[#"):
                return token  # [#Headers], [#Totals]
            row = "@" if token[1:2] == "@" else ""  # [@Column], the cell in the same row.
            inner = re.sub(r"'(.)", r"\1", token[1+len(row):-1], flags=re.S)
            new = change(inner)
            return token if new == inner else "[" + row + (re.sub(r"([\[\]#'@])", r"'\1", new) or "_") + "]"
        q = token[0]
        inner = token[1:-1].replace(q*2, q)
        new = anchor(inner, change) if kind == "string" and PLACE.match(inner) else change(inner)
        if new == inner:
            return token
        if kind == "string" and len(new) > MAX_STRING >= len(inner):
            raise BadReplacement(f"a text in a formula would be longer than {MAX_STRING} characters. Choose shorter "
                                 "replacements")
        return q + (new.replace(q, q*2) or "_"*(kind == "quoted")) + q
    return FORMULA_TOKEN.sub(one, value)


def field(value, change):
    """Replace names in a Word field code and keep its keyword and switches."""
    head = re.match(r'\s*([^\s"\\]*)', value)
    word = head[1].upper()
    if word.startswith("="):
        return formula(value, change)
    cut = head.end() if word in FIELDS_OF_WORD else 0
    out, last, switch = [value[:cut]], cut, ""
    for m in FIELD_TOKEN.finditer(value, cut):
        token, before, switch = m[0], switch, (m["switch"] or "")
        new = token
        bookmark = before in ("\\l", "\\b") or m["name"] and (not cut or word in BOOKMARK_FIELDS)
        if m["name"]:
            new = change(token)
            if new != token and re.fullmatch(r"\w+", token):
                new = identifier(token, new, False) if bookmark else new
                if re.search(r'[\s"]', new):
                    new = '"' + re.sub(r'([\\"])', r"\\\1", new) + '"'
        elif m["text"] is not None:
            inner = m["text"]
            # A path is written with doubled backslashes. Some programs do not double them: then they stay so.
            paired = "\\" not in re.sub(r'\\[\\"]', "", inner)
            plain = re.sub(r'\\([\\"])', r"\1", inner) if paired else inner
            text = change(plain)
            if text != plain:
                text = identifier(plain, text, False) if bookmark and re.fullmatch(r"\w+", plain) else text
                new = '"' + (re.sub(r'([\\"])', r"\\\1", text) if paired else text.replace('"', '\\"')) + '"'
        out += [value[last:m.start()], new]
        last = m.end()
    return "".join(out) + value[last:]


def visio(value, change):
    """A formula of Visio: the text in quotation marks and the names of pages belong to the author."""
    value = re.sub(r"(?<=Pages\[)[^\]]*(?=\])", lambda m: change(m[0]), value)
    return re.sub(r'"[^"]*"', lambda m: '"' + change(m[0][1:-1]).replace('"', "") + '"', value)


def number_format(value, change):
    """A cell format: the text in quotation marks and the currency belong to the author."""
    value = re.sub(r"(?<=\[\$)[^\]-]+", lambda m: re.sub(r"[\[\]-]", " ", change(m[0])), value)
    return re.sub(r'"[^"]*"', lambda m: '"' + change(m[0][1:-1]).replace('"', "") + '"', value)


def header(value, change):
    """The header or the footer of a sheet: `&L&"Arial,Bold"&10Text && more&RPage &P`."""
    tokens = [(m.lastgroup, m[0]) for m in HEADER_TOKEN.finditer(value)]
    new = change.pieces([(k, text.replace("&&", "&")) if kind == "text" else (None, "\n" if kind == "gap" else "")
                         for k, (kind, text) in enumerate(tokens)])
    out = [new[k].replace("&", "&&") if k in new and new[k] != text.replace("&&", "&") else text
           for k, (_, text) in enumerate(tokens)]
    for k in range(1, len(out)):
        if out[k] != tokens[k][1] and out[k][:1].isdigit() and re.fullmatch(r"&\d+", out[k-1]):
            out[k] = " " + out[k]  # Otherwise the text would become a part of the font size.
    return "".join(out)


def header_text(value):
    return "".join({"text": m[0].replace("&&", "&"), "gap": "\n"}.get(m.lastgroup, "") for m in HEADER_TOKEN.finditer(value))


class Slot:
    """One text node: its place among the pieces, the decoded text and how it may be changed. A paragraph also lists
    its breaks, as plain characters between the slots."""
    __slots__ = ("place", "tag", "text", "raw", "kind", "inserted", "deleted")

    def __init__(self, place, tag, text, kind, inserted, deleted):
        self.place, self.tag, self.text, self.raw, self.kind = place, tag, text, text, kind
        self.inserted, self.deleted = inserted, deleted


class Part:
    """An XML part as pieces of its source. Only text nodes, attribute values and comments can change; the rest is
    copied as it is, so an untouched part keeps its bytes."""

    def __init__(self, name, xml, macros=False):
        self.name, self.macros = name, macros
        self.foreign = name.startswith(("customXml/item", "visio/data/")) and not name.startswith("customXml/itemProps")
        self.book = name.startswith("xl/")
        self.pieces, self.groups, self.tags, self.comments = [], [], [], []
        self.packed = {}  # Data stored as base64 text, by place.
        self.tracked = False  # Inserted or deleted text is present, so a paragraph has more than one reading.
        self.parse(xml)

    def __str__(self):
        return "".join(self.pieces)

    def parse(self, xml):
        relations = self.name.endswith(".rels")
        content_types = self.name == "[Content_Types].xml"
        cells = self.name.startswith("xl/worksheets/")
        loose = self.name.endswith(".vml")  # Excel writes <br> without the slash there.
        position, stack, change, same = 0, [], Counter(), {}
        while m := TOKEN.match(xml, position):
            position = m.end()
            place = len(self.pieces)
            self.pieces.append(same.setdefault(m[0], m[0]) if len(m[0]) < 40 else m[0])
            if (tag := m["open"]) is not None:
                name, attrs = local(tag), m["attrs"]
                closed = attrs.endswith("/") or loose and name == "br"
                if not content_types and "=" in attrs and not (cells and name in ("c", "row")):
                    self.tags.append((place, name, relations))
                holder = stack[-1][1] if stack else None
                if holder is not None and name in BREAKS:
                    holder["text"].append(BREAKS[name])
                elif holder is not None and name == "fldChar":
                    holder["field"] = []
                    self.groups.append(("field", holder["field"]))
                if closed:
                    continue
                if name in CONTAINERS and (name != "div" or loose):
                    holder = dict(whole=name in WHOLE, text=[], field=[])
                    self.groups += [("text", holder["text"]), ("field", holder["field"])]
                stack.append((name, holder, place, tag))
                change[CHANGES.get(name)] += 1
            elif m["close"] is not None:
                if not stack or stack[-1][3] != m["close"]:
                    raise UnreadablePackage("Malformed XML part")
                change[CHANGES.get(stack.pop()[0])] -= 1
            elif (value := m["text"]) is not None or m["cdata"] is not None:
                kind = "text" if value is not None else "cdata"
                value = decode(value) if value is not None else m["cdata"]
                name, holder, opened, _ = stack[-1] if stack else ("", None, 0, "")
                if not stack or not value.strip() and name not in RUN_TEXT and not (holder and holder["whole"]):
                    continue
                if (name in MACHINE_TEXT or self.foreign and len(value) > 200) and PACKED.match(value):
                    self.packed[place] = value
                if content_types or place in self.packed or name in MACHINE_TEXT and not self.foreign:
                    continue
                if name == "v" and NUMBER.match(value):
                    continue  # A cell that stores a number or the index of a string cannot hold words.
                slot = Slot(place, opened, value, kind, change["inserted"] > 0, change["deleted"] > 0 or name == "delText")
                if name in FIELD_TEXT and holder is not None:
                    holder["field"].append(slot)
                elif holder is not None and (name in RUN_TEXT or holder["whole"]):
                    self.tracked = self.tracked or slot.inserted or slot.deleted
                    holder["text"].append(slot)
                else:
                    self.groups.append((self.kind(name, value), [slot]))
            elif m["comment"] is not None:
                self.comments.append(place)
            elif m["doctype"] is not None and not self.name.lower().endswith(".svg"):
                raise UnreadablePackage("An XML part with a document type declaration")
        if position != len(xml) or stack:  # Text that is no token, or an element without its end.
            raise UnreadablePackage("Malformed XML part")

    def kind(self, element, value):
        if self.foreign:
            return "text"
        if element in FORMULAS or element == "lpstr" and re.match(r"'(?:[^']|'')*'!", value):
            return "formula"
        return "header" if element in HEADERS else "text"

    # -- attributes

    def built_in(self, element, name, value):
        """The value is a name that Office gave, such as a style or a font that everybody has."""
        if self.font(element, name):  # The theme lists a font for each script of the world.
            return element == "font" and name in ("script", "typeface") or bool(COMMON_FONT.match(value))
        if name not in WORDS and value in OFFICE_WORDS or name == "style" and ":" in value:
            return True
        if name == "val" and element in STYLE_NAMES or name == "styleId" or (element, name) == ("cellStyle", "name"):
            return bool(BUILT_IN_STYLE.match(re.sub(r"[\s-]", "", value).lower()))
        return bool(BUILT_IN.match(value))

    def font(self, element, name):
        return name in FONTS or (element, name) in FONT_PAIRS or self.book and (element, name) == ("name", "val")

    def way(self, element, attribute, value, relations, external):
        """How the dictionary changes an attribute, or None for a value that Office reads as a keyword."""
        name = local(attribute)
        if attribute.startswith("xmlns") or not value:
            return None
        if relations:
            return None if name != "Target" else "anchor" if value.startswith("#") else "text" if external else None
        if self.foreign:
            return "text"
        if (name in MACHINE_ATTRIBUTES or element in MACHINE_ELEMENTS or attribute.startswith("r:")
                or self.font(element, name) or self.built_in(element, name, value)):
            return None
        if (element, name) in IDENTIFIERS:
            return "identifier"
        if name == "instr":
            return "field"
        if name in FORMULA_ATTRIBUTES or name == "location":
            return "anchor" if name == "location" else "formula"
        if name == "formatCode" or name == "F" and element == "Cell":
            return "format" if name == "formatCode" else "visio"
        if name in WORDS or name == "val" and element in WORD_VALUES or (element, name) in WORD_PAIRS:
            return "text"
        return None if KEYWORD.match(value) else "text"

    def attributes(self, place, relations):
        """(match, name, value, way) of each attribute. The match points into the piece."""
        piece = self.pieces[place]
        found = [(m, m[1], decode(m[3][1:-1])) for m in ATTRIBUTE.finditer(piece)]
        element = local(re.match(r"<([^\s/>]+)", piece)[1])
        external = relations and any(local(n) == "TargetMode" and v == "External" for _, n, v in found)
        return element, [(m, n, v, self.way(element, n, v, relations, external)) for m, n, v in found]

    def retag(self, place, relations, change):
        """Rewrite the attributes of one tag. `change(element, name, value, way)` returns the new value."""
        element, found = self.attributes(place, relations)
        out, position, piece = [], 0, self.pieces[place]
        for m, name, value, way in found:
            new = change(element, name, value, way)
            if new != value:
                q = m[3][0]
                out += [piece[position:m.start(3)], q, encode(new, "&<>\r\n\t" + q), q]
                position = m.end(3)
        if out:
            self.pieces[place] = "".join(out) + piece[position:]

    # -- dictionary

    def texts(self, keep=lambda slot: True):
        """The text of every paragraph, cell and field. `keep` selects one reading of the tracked changes."""
        for kind, items in self.groups:
            if items:
                text = "".join(s if isinstance(s, str) else s.text for s in items if isinstance(s, str) or keep(s))
                yield header_text(text) if kind == "header" else text
        for place in self.comments:
            yield self.pieces[place][4:-3]

    def labels(self):
        """The attributes that the dictionary may change."""
        for place, _, relations in self.tags:
            for _, _, value, way in self.attributes(place, relations)[1]:
                if way:
                    yield value

    def readings(self):
        """Tracked changes hide a name from the joined text: read it as it is, after the changes and before them."""
        if not self.tracked:
            return [lambda s: True]
        return [lambda s: True, lambda s: not s.deleted, lambda s: not s.inserted]

    def live(self, rules):
        """The rules that can match somewhere in the part. A rule may also match only the result of an earlier one."""
        # NUL separates the values: no word, space or literal of a rule can match across it.
        values = dict.fromkeys(v for keep in self.readings() for v in self.texts(keep))
        texts = spellings("\0".join([*values, *self.labels()]))
        found = [r for r in rules if r.contextual] + matching(rules, texts)
        out, later, loose = [], texts, False
        for r in rules if found else ():
            if loose or r in found or later is not texts and matching([r], later):
                out.append(r)
                later = [r.sub(t) for t in later]
                loose = loose or r.contextual or r.is_regex and bool(
                    re.search(r"(?<!\\)\.|\\[SWD]|\[\^", r.pattern.pattern))
        return out

    def replace(self, rules):
        rules = self.live(rules)
        if not rules:
            return
        change = Change(rules)
        for kind, items in self.groups:
            if items:
                self.group(kind, items, change)
        for place, _, relations in self.tags:
            self.retag(place, relations, lambda element, name, value, way: self.reword(value, way, change, element, local(name)))
        for place in self.comments:
            self.pieces[place] = "<!--" + re.sub(r"-(?=-|\Z)", "- ", change(self.pieces[place][4:-3])) + "-->"

    def reword(self, value, way, change, element, name):
        if way is None:
            return value
        if way == "identifier":
            return identifier(value, change(value), self.book)
        if way == "formula":
            return formula(value, change, self.macros)
        if way == "anchor":
            return anchor(value, change, self.book)
        new = dict(field=field, format=number_format, visio=visio).get(way, lambda v, c: c(v))(value, change)
        if name == "Target" and " " not in value:
            new = new.replace(" ", "%20")
        # A pseudonym can be empty, a name cannot.
        return new or "_" if element == "name" or name in ("name", "displayName", "styleId", "Name", "NameU") else new

    def group(self, kind, items, change):
        slots = [s for s in items if isinstance(s, Slot)]
        old = "".join(s.text for s in slots)
        if kind == "field" and len({(s.inserted, s.deleted) for s in slots}) > 1:
            self.paragraph(items, change)  # Two codes in one place. Each run keeps its part.
        elif kind == "field":
            new = field(old, change)
            if new != old:
                for s in slots:
                    s.text = ""
                slots[0].text = new
        elif kind == "formula":
            slots[0].text = formula(old, change, self.macros)
        elif kind == "header":
            slots[0].text = header(old, change)
        else:
            self.paragraph(items, change)
        for s in slots:
            if s.text != s.raw:
                self.write(s)

    @staticmethod
    def paragraph(items, change):
        """A name can be divided between runs. With tracked changes the text has two readings, after the changes and
        before them. Both have to read well, and both use the runs that did not change."""
        slots = {k: s for k, s in enumerate(items) if isinstance(s, Slot)}
        common = [k for k, s in slots.items() if not s.inserted and not s.deleted]

        def put(new):
            for k, text in new.items():
                slots[k].text = text

        def read(step, hidden, own):
            return step.pieces([(None, s) if isinstance(s, str) else (k, s.text) for k, s in enumerate(items)
                                if isinstance(s, str) or not getattr(s, hidden)], lambda k: (k in common) == own)

        def both(step, own):
            """New texts of the runs, whether both readings agree on the common ones, and whether they contradict."""
            after, before = read(step, "deleted", own), read(step, "inserted", own)
            new, agree, clash = {**before, **after}, True, False
            for k in common:
                old = slots[k].text
                a, b = after.get(k, old), before.get(k, old)
                new[k] = b if a == old else a
                agree, clash = agree and a == b, clash or a != b and old not in (a, b)
            return new, agree, clash

        # The pseudonym stands in a common run. When that run belongs to two names, as in "<del>Jane </del><ins>Janet
        # </ins>Roe", each of them goes to its own run. If this does not help either, the rules are applied one by one.
        new, agree, clash = both(change, False)
        if not agree:
            second = both(change, True)
            if second[1]:
                new = second[0]
            elif clash:
                for r in change.rules:
                    new, _, clash = both(Change([r]), False)
                    if clash:  # The rule itself reads the common run in two ways: one reading after the other.
                        put(read(Change([r]), "deleted", False))
                        new = read(Change([r]), "inserted", False)
                    put(new)
        put(new)
        # What one reviewer inserted and another deleted is in neither reading.
        put(change.pieces([(k, s.text) if isinstance(s, Slot) and s.inserted and s.deleted else (None, "\n")
                           for k, s in enumerate(items)]))

    def write(self, slot):
        if slot.kind == "cdata":
            self.pieces[slot.place] = "<![CDATA[" + slot.text.replace("]]>", "]] >") + "]]>"
            return
        self.pieces[slot.place] = encode(slot.text)
        opened = self.pieces[slot.tag]
        name = opened[1:].split(None, 1)[0].rstrip("/>")
        if (slot.text != slot.text.strip() and local(name) in RUN_TEXT | FIELD_TEXT and not name.startswith("a:")
                and "xml:space" not in opened):
            self.pieces[slot.tag] = opened[:-1] + ' xml:space="preserve">'

    def everything(self):
        """Every value in the part, also those that the dictionary must not touch: names of macros and namespaces,
        keywords, instructions. Only values that cannot hold a name are left out."""
        relations, cells = self.name.endswith(".rels"), self.name.startswith("xl/worksheets/")
        for keep in self.readings():
            yield from self.texts(keep)
        index, element = False, ""  # The cell stores the number of a shared string.
        for place, piece in enumerate(self.pieces if self.name != "[Content_Types].xml" else ()):
            if not piece:
                continue  # The text of this run went to another one.
            if piece[0] != "<":
                if (place not in self.packed and not EMPTY.match(piece) and not (index and piece.isdigit())
                        and element not in HEADERS):
                    yield decode(piece)
            elif piece[1] in "?!":
                if not piece.startswith("<?xml "):
                    yield piece.strip("<>")
            elif piece[1] != "/":
                element = local(re.match(r"<([^\s/>]+)", piece)[1])
                if self.foreign:
                    yield element
                elif cells and element == "c":
                    index = re.search(r"""\st\s*=\s*["']s["']""", piece) is not None
                if (element in MACHINE_ELEMENTS or cells and element in ("c", "row")
                        or relations and "External" not in piece and '="#' not in piece):
                    continue
                for m in ATTRIBUTE.finditer(piece):
                    value = decode(m[3][1:-1])
                    if self.foreign:
                        yield local(m[1])
                    if not (EMPTY.match(value) or self.built_in(element, local(m[1]), value) or local(m[1]) == "gfxdata"
                            or relations and m[1] in ("Id", "Type")):
                        yield value

    def left(self, rules):
        """Values that still hold words of the dictionary after the replacement."""
        values = list(dict.fromkeys(self.everything())) if rules else []
        texts = spellings("\0".join(values))
        rules = [r for r in rules if r.contextual] + matching(rules, texts)
        return [v for v in values if any(r.sub(t) != t for t in spellings(v) for r in rules)] if rules else []

    # -- people

    def authors(self):
        """(place, name) of the people named by comments, tracked changes, revisions and the list of reviewers."""
        for place, element, relations in self.tags:
            if relations or self.foreign:
                continue
            for m in ATTRIBUTE.finditer(self.pieces[place]):
                name = local(m[1])
                if (name in ("author", "userName", "refreshedBy") or name in ("name", "Name") and element in PERSON
                        or (element, name) in (("person", "displayName"), ("scenario", "user"))):
                    yield place, decode(m[3][1:-1]).strip()
        for _, items in self.groups:
            if len(items) == 1 and isinstance(items[0], Slot):
                if re.match(r"<(?:[\w.-]+:)?author[\s>]", self.pieces[items[0].tag]):
                    yield None, items[0].text.strip()

    def initials(self, pseudonym):
        """Comment initials follow the pseudonym of the comment author."""
        for place, name in list(self.authors()):
            if place is not None and pseudonym(name):
                short = "".join(w if w.isdigit() else w[0].upper() for w in name.split())
                self.retag(place, False, lambda element, key, value, way: (
                    short if local(key) in ("initials", "Initials") else value))

    def logins(self):
        """Replace the login in the paths of a user's folder and return the logins. The text of the document stays."""
        found = []
        relations = self.name.endswith(".rels")

        def clean(element, key, value, way):
            rx = PROFILE
            if relations:
                rx = HOME if way and not re.match(r"(?!file:)[a-z]{2,}:", value, re.I) else None
            if rx is None:
                return value
            found.extend(m[2] for m in rx.finditer(value))
            return rx.sub(r"\1user", value)
        for place, _, _ in self.tags:
            if FOLDER.search(self.pieces[place]):
                self.retag(place, relations, clean)
        for kind, items in self.groups:
            if kind == "field" and items:
                states = {(s.inserted, s.deleted): [] for s in items}
                for s in items:
                    states[s.inserted, s.deleted].append(s)
                for same in states.values():
                    text = "".join(s.text for s in same)
                    if PROFILE.search(text):
                        found.extend(m[2] for m in PROFILE.finditer(text))
                        for s in same:
                            s.text = ""
                        same[0].text = PROFILE.sub(r"\1user", text)
                        for s in same:
                            self.write(s)
                            s.raw = s.text
        return found

    def drawings(self, change=lambda raw: raw):
        """Word keeps a packed copy of a shape, with its name and description, in an attribute of the old markup.
        Returns the packages and replaces each with `change(package)`."""
        found = []

        def repack(element, key, value, way):
            if local(key) != "gfxdata":
                return value
            raw = unpacked(value)
            if raw is None or not raw.startswith(b"PK"):
                return value
            found.append(raw)
            new = change(raw)
            return value if new == raw else base64.b64encode(new).decode("ascii")
        for place, _, relations in self.tags:
            if "gfxdata" in self.pieces[place]:
                self.retag(place, relations, repack)
        return found


def unpacked(value):
    """The bytes of a base64 text, or None."""
    try:
        return base64.b64decode("".join(value.split()), validate=True)
    except (binascii.Error, ValueError):
        return None


# --- metadata -----------------------------------------------------------------------------------------------------

def emptied(xml, *names):
    return re.sub(rf"(<((?:[\w.-]+:)?(?:{'|'.join(names)}))(?:\s[^<>]*)?(?<!/)>)(?:[^<]|<!\[CDATA\[.*?\]\]>)*(</\2\s*>)", r"\1\3",
                  xml, flags=re.S)


# Properties that name a sensitivity label, the people a SharePoint file is shared with, or its place there.
PERSONAL = re.compile(r"""<((?:[\w.-]+:)?property)\s(?:[^<>]*\s)?name\s*=\s*["'](?:MSIP_Label_|SharedWith(?:Users|Details)["']|"""
                      r"""display_urn|_dlc_DocId(?:Url)?["'])[^<>]*>.*?</\1\s*>""", re.S)


def generic(name, xml):
    """Changes that need no dictionary."""
    name = name.lower()
    if name == "docprops/core.xml" or name.endswith(".psmdcp"):
        xml = emptied(xml, "creator", "lastModifiedBy")
    elif name == "docprops/app.xml":
        xml = emptied(xml, "Company", "Manager")
    elif name == "docprops/custom.xml":
        xml = PERSONAL.sub("", xml)
    elif name == "docmetadata/labelinfo.xml":
        xml = re.sub(r"<((?:[\w.-]+:)?label)\s[^<>]*?(?:/>|>.*?</\1\s*>)", "", xml, flags=re.S)
    elif name.startswith("customxml/"):
        xml = emptied(xml, "SharedWithDetails", "_dlc_DocId")
        xml = re.sub(r"<((?:[\w.-]+:)?UserInfo)(?:\s[^<>]*)?(?<!/)>.*?</\1\s*>", lambda m: emptied(m[0], "DisplayName"), xml, flags=re.S)
        xml = re.sub(r"(<((?:[\w.-]+:)?_dlc_DocIdUrl)(?:\s[^<>]*)?(?<!/)>)(.*?)(</\2\s*>)",
                     lambda m: m[1] + re.sub(r">[^<]+<", "><", m[3]) + m[4], xml, flags=re.S)
    elif name.startswith("xl/") and "absPath" in xml:
        xml = re.sub(r"<((?:[\w.-]+:)?AlternateContent)\b[^<>]*>(?:(?!</?\1\b).)*?<(?:[\w.-]+:)?absPath\b.*?</\1\s*>", "",
                     xml, flags=re.S)
    return xml


SP_PROPERTY = re.compile(
    r"""(<(?:[\w.-]+:)?property\b[^<>]*?\sname\s*=\s*['"](?:ContentTypeId|_dlc_DocIdItemGuid)['"][^<>]*>"""
    r"""\s*<(?:[\w.-]+:)?(?:lpwstr|bstr|string)\b[^<>]*>\s*)([{}0-9a-fx-]+)(?=\s*</)""", re.I)
SP_SCHEMA = re.compile(r"<(?:[\w.-]+:)?contentTypeSchema\b[^<>]*>", re.I)
SP_ATTRIBUTE = re.compile(
    r"""(\s(?:[\w.-]+:)?(?:contentTypeID|versionID)\s*=\s*['"])([{}0-9a-fx-]+)(?=['"])""", re.I)


def sharepoint(name, xml):
    """Keep built-in content types and the shape of IDs. Never replace arbitrary GUIDs in document text."""
    def mask(match):
        prefix, value = match.groups()
        # A custom SharePoint content type appends 00 and a GUID to a built-in parent.
        custom = re.fullmatch(r"(0x(?:[0-9a-f]{2})*?00)([0-9a-f]{32,})", value, re.I)
        if custom:
            return prefix + custom[1] + "0" * len(custom[2])
        if re.fullmatch(r"\{?(?:[0-9a-f]{32}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\}?", value, re.I):
            return prefix + re.sub(r"[0-9a-fA-F]", "0", value)
        return match[0]

    if name == "docProps/custom.xml":
        return SP_PROPERTY.sub(mask, xml)
    if name.startswith("customXml/") and name.endswith(".xml"):
        return SP_SCHEMA.sub(lambda tag: SP_ATTRIBUTE.sub(mask, tag[0]), xml)
    return xml


# The ID of a Microsoft 365 account, of a Windows domain account or of a Microsoft account, beside the names of reviewers.
ACCOUNT = re.compile(r"""(\s(?:[\w.-]+:)?userId\s*=\s*["'])(S::[^"']*::[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}"""
                     r"""|S-1-5-21-[\d-]+|(?=[A-Fa-f]*\d)[0-9A-Fa-f]{6,16})(?=["'])""")
LOGIN = (r"(?!(?:user\d*|user_?name|Public|Default|Default User|All Users|Shared|Data|u|Administrator|Общие|%[^%]*%)[\\/])"
         r"[^\\/\"<>|:*?=\r\n]+(?=[\\/])")
HOME = re.compile(rf"([\\/](?:Users|Documents and Settings)[\\/]+)({LOGIN})", re.I)
# The same in any text: only a full path counts, because /users/ is also common in addresses of web services.
PROFILE = re.compile(rf"((?:\b[A-Za-z]:[\\/]+(?i:Users|Documents and Settings)|(?:^|file:/{{2,3}})/?(?:Users|home))[\\/]+)({LOGIN})")
FOLDER = re.compile(r"Users|Documents and Settings|/home/", re.I)


def accounts(xml):
    def mask(m):
        head, at, last = m[2].rpartition("::")
        last = "S-1-5-21-0-0-0-0" if last.startswith("S-") else re.sub(r"[0-9A-Fa-f]", "0", last)
        return m[1] + head + at + last
    return ACCOUNT.sub(mask, xml) if "userId" in xml else xml


def homes(name, xml):
    """The login in the paths that Office saves in the text of the properties and in the data connections."""
    return HOME.sub(r"\1user", xml) if name in ("docProps/app.xml", "xl/connections.xml") else xml


def source(raw):
    """Codec, byte order mark and text of an XML part."""
    try:
        for mark, codec in ((b"\xef\xbb\xbf", "utf-8"), (b"\xff\xfe", "utf-16-le"), (b"\xfe\xff", "utf-16-be")):
            if raw.startswith(mark):
                return codec, mark, raw[len(mark):].decode(codec)
        head = re.match(rb"<\?xml[^>]*?encoding\s*=\s*[\"']([\w.-]+)[\"']", raw)
        codec = head[1].decode("ascii") if head else "utf-8"
        return codec, b"", raw.decode(codec)
    except (LookupError, UnicodeError):
        raise UnreadablePackage("Unknown encoding of an XML part") from None


def well_formed(xml):
    try:
        expat.ParserCreate("utf-8").Parse(xml.encode("utf-8"), True)
        return True
    except (expat.ExpatError, ValueError):
        return False


def read_part(name, raw):
    """Codec, byte order mark and text of an XML part that a program can read."""
    if len(raw) > MAX_XML:
        raise UnreadablePackage("An XML part is too large")
    codec, mark, xml = source(raw)
    # The old drawings of Excel may have <br> without its end, and Excel reads them.
    if "<!ENTITY" in xml or not name.endswith(".vml") and not well_formed(xml):
        raise UnreadablePackage("Malformed XML part")
    return codec, mark, xml


def cleaned(name, xml):
    """The part without the metadata that needs no dictionary."""
    return homes(name, accounts(sharepoint(name, generic(name, xml))))


def xml_part(name, raw, rules, paths, *, nesting=None, macros=False):
    nesting = nesting or Nesting()
    codec, mark, xml = read_part(name, raw)
    part = Part(name, cleaned(name, xml), macros)
    part.logins()
    part.replace(rules.active(paths))
    part.initials(rules.pseudonym)
    part.drawings(lambda package: office(package, rules, paths, nesting=nesting.inside("shapes"))[0])
    new = str(part)
    if new == xml:
        return raw
    if name.startswith("xl/threadedComments/"):  # They store the place and the length of a name in the text.
        new = re.sub(r"<((?:[\w.-]+:)?mentions)\b[^<>]*(?<!/)>.*?</\1\s*>", "", new, flags=re.S)
    if not well_formed(new) and well_formed(xml):
        raise BadReplacement(f"{name}: a replacement would break the XML of this part")
    unique_names(name, xml, new)
    return mark + new.encode(codec, "xmlcharrefreplace")


# --- names that must stay unique ----------------------------------------------------------------------------------

def attributes_of(xml, element, *names):
    for tag in re.finditer(rf"<(?:[\w.-]+:)?{element}\s[^<>]*>", xml):
        found = {local(m[1]): decode(m[3][1:-1]) for m in ATTRIBUTE.finditer(tag[0])}
        yield tuple(found.get(name, "") for name in names)


def repeated(values):
    """Office compares names without regard to case."""
    values = [tuple(v.casefold() for v in value) for value in values]
    return len(set(values)) != len(values)


def unique_names(part, old, new):
    """Office repairs or refuses a file where two sheets, ranges, columns, styles or items of a list have one name."""
    root = re.search(r"<(?:[\w.-]+:)?(workbook|table|styles|pivotCacheDefinition|document|hdr|ftr)[\s>]", new[:4096])
    if not root:
        return

    def refuse(what):
        raise BadReplacement(f"{part}: two {what} would get the same name. Give each its own replacement")

    def check(what, element, *names, block=None):
        if block is None:
            pairs = [(old, new)]
        else:
            rx = re.compile(rf"<((?:[\w.-]+:)?{block})(?:\s[^<>]*)?(?<!/)>(.*?)</\1\s*>", re.S)
            pairs = zip([m[2] for m in rx.finditer(old)], [m[2] for m in rx.finditer(new)])
        for before, after in pairs:
            if repeated(attributes_of(after, element, *names)) and not repeated(attributes_of(before, element, *names)):
                refuse(what)
    if root[1] == "workbook":
        kept = set(attributes_of(old, "sheet", "name"))
        if any(not 0 < len(v) < 32 or re.search(r"[\[\]:*?/\\]|^'|'$", v)
               for v, in set(attributes_of(new, "sheet", "name")) - kept):
            raise BadReplacement(f"{part}: a sheet name would be longer than 31 characters or contain one of "
                                 r"[ ] : * ? / \. Choose a shorter replacement")
        check("sheets", "sheet", "name")
        check("named ranges", "definedName", "name", "localSheetId")
    elif root[1] == "table":
        check("columns of a table", "tableColumn", "name")
    elif root[1] == "styles":
        check("styles", "style", "styleId")
    elif root[1] == "pivotCacheDefinition":
        check("items of a pivot table", "s", "v", block="sharedItems")
    else:
        for block in ("dropDownList", "comboBox"):
            check("items of a drop-down list", "listItem", "displayText", "value", block=block)


def table_names(texts):
    if repeated(name for part, raw in texts.items() if part.startswith("xl/tables/") and part.endswith(".xml")
                for name in attributes_of(source(raw)[2], "table", "displayName")):
        raise BadReplacement("Two tables would get the same name. Give each its own replacement")


# --- Office packages ----------------------------------------------------------------------------------------------

PRINTER_PART = re.compile(r"(?:^|/)printerSettings\d*\.bin$", re.I)
UNC_PREFIX = "\\\\".encode("utf-16-le")
DEVICE_BYTES = 64  # DEVMODEW.dmDeviceName is WCHAR[32].


def network_printer(raw):
    if not raw.startswith(UNC_PREFIX):
        return False
    if len(raw) < DEVICE_BYTES:
        raise UnreadablePackage("Truncated printer device field")
    return True


def printer(raw, rules, paths):
    """Overwrite the network device field in place. Keep offsets and the driver-specific tail intact."""
    if network_printer(raw):
        raw = "Printer".encode("utf-16-le").ljust(DEVICE_BYTES, b"\0") + raw[DEVICE_BYTES:]
    for r in rules.active(paths):
        if not re.fullmatch(r"[ -~]+", r.literal):
            continue
        enc = r.literal.encode("utf-16-le")
        raw = raw.replace(enc, "User".encode("utf-16-le")[:len(enc)].ljust(len(enc), b"\0"))
    return raw


def part_label(name, number):
    """A name for error messages. The name of an attachment can hold the name of a person."""
    folder, _, file = name.rpartition("/")
    return f"{folder}/ part {number} ({file.rpartition('.')[2][:5].lower()})"


def is_package(data, names):
    """Treat a damaged Office attachment as a package even when its ZIP signature is missing."""
    return data.startswith(b"PK") or any(name.lower().endswith(OFFICE) for name in names)


def package_parts(raw, nesting):
    """Read the same attachments in check and apply, including ZIP data stored as a binary part."""
    spent = nesting.spent
    spent[nesting.kind] += 1
    if nesting.depth > MAX_DEPTH or spent[nesting.kind] > LIMITS[nesting.kind]:
        raise UnreadablePackage("Office package nesting limit exceeded")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as src:
            entries = src.infolist()
            if {"xl/workbook.bin", "META-INF/manifest.xml"} & {info.filename for info in entries}:
                raise UnreadablePackage("Binary workbook or OpenDocument file")
            spent["bytes"] += sum(info.file_size for info in entries)
            if spent["bytes"] > MAX_UNPACKED:
                raise UnreadablePackage("Office package is too large")
            for info in entries:
                with src.open(info) as part:
                    data = part.read(info.file_size)  # A part that is larger than it says fails the checksum.
                yield info, data, is_package(data, (info.filename,))
    except UnreadablePackage:
        raise
    except Exception:  # Every way of compression has errors of its own, and none of them may look like a clean file.
        raise UnreadablePackage("Cannot read Office package") from None


def is_xml(name):
    return name.lower().endswith((".xml", ".rels", ".vml", ".psmdcp"))


def as_xml(name, data):
    """The part is XML by its name, or it can be read as XML, such as a drawing in the SVG format."""
    if is_xml(name):
        return True
    if not data[:200].lstrip(b"\xef\xbb\xbf\r\n\t ").startswith((b"<?xml", b"<svg")):
        return False
    try:
        return bool(Part(name, read_part(name, data)[2]))
    except UnreadablePackage:
        return False


def has_macros(contents):
    return any("vbaproject" in info.filename.lower() for info, _, _ in contents)


def zip_comments(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as src:
        return src.comment or any(info.comment for info in src.infolist())


THUMBNAIL = re.compile(r"""<(?:[\w.-]+:)?Relationship\s[^<>]*?/metadata/thumbnail["'][^<>]*?(?:/>|>\s*</[^>]*>)""")


def thumbnails(parts):
    """Preview pictures of the first page. They show the document as it was before the replacements."""
    found = set()
    for info, data in parts:
        if info.filename == "_rels/.rels":
            for tag in THUMBNAIL.finditer(source(data)[2]):
                target = re.search(r"""\sTarget\s*=\s*["']/?([^"']+)""", tag[0])
                if target:
                    found.add(decode(target[1]))
        elif info.filename.lower().startswith("docprops/thumbnail."):
            found.add(info.filename)
    return found


def forget(name, raw, dropped):
    """Remove the relationship and the content type of the dropped previews."""
    codec, mark, xml = source(raw)
    if name == "_rels/.rels":
        new = THUMBNAIL.sub("", xml)
    else:
        new = xml
        for part in dropped:
            new = re.sub(rf"""<(?:[\w.-]+:)?Override\s[^>]*PartName\s*=\s*["']/{re.escape(encode(part))}["'][^>]*?(?:/>|>\s*</[^>]*>)""",
                         "", new)
    return raw if new == xml else mark + new.encode(codec)


def office(raw, rules, paths=(), *, nesting=None):
    """New bytes of an Office package and the digests of its changed parts, or (raw, {}) when nothing changes."""
    parts, changed, texts = [], {}, {}
    nesting = nesting or Nesting()
    contents = list(package_parts(raw, nesting))
    dropped, macros = thumbnails([(info, data) for info, data, _ in contents]), has_macros(contents)
    for number, (info, data, embedded) in enumerate(contents, 1):
        name, new = info.filename, data
        if name in dropped:
            changed[name] = (hashlib.sha256(data).hexdigest(), "")
            continue
        if dropped and name in ("_rels/.rels", "[Content_Types].xml"):
            new = forget(name, data, dropped)
        if embedded:
            try:
                new, _ = office(data, rules, paths, nesting=nesting.inside())
            except (UnreadablePackage, BadReplacement) as exc:
                raise type(exc)(f"{part_label(name, number)}: {exc}") from None
        elif as_xml(name, data):
            new = texts[name] = xml_part(name, new, rules, paths, nesting=nesting, macros=macros)
        elif PRINTER_PART.search(name):
            new = printer(data, rules, paths)
        if new != data:
            changed[name] = (hashlib.sha256(data).hexdigest(), hashlib.sha256(new).hexdigest())
        parts.append((info, new))
    if not changed and not zip_comments(raw):
        return raw, {}
    if any(name.startswith("xl/tables/") for name in changed):
        table_names(texts)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as dst:
        for info, data in parts:
            info.comment = b""
            dst.writestr(info, data)
    return buffer.getvalue(), changed


# --- pictures and writing ------------------------------------------------------------------------------------------

PICTURES = (b"\x89PNG", b"\xff\xd8\xff", b"GIF8", b"II*\0", b"MM\0*", b"\x01\0\0\0", b"\xd7\xcd\xc6\x9a")
PICTURE_NAMES = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".webp", ".emf", ".wmf", ".emz", ".wmz",
                 ".svg", ".ico", ".wdp", ".jxr", ".heic")


def is_picture(data):
    return data.startswith(PICTURES) or data[:2] == b"BM" and b"\0" in data[:32] or (
        data[:4] == b"RIFF" and data[8:12] == b"WEBP")


def save(path, data):
    """Write a file so that an error leaves the previous one in place."""
    path = path.resolve()  # A link keeps leading to the file.
    if path.exists() and not os.access(path, os.W_OK):
        raise PermissionError(13, "The file is read-only", str(path))
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=".anonymize-")
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(data)
        if path.exists():
            shutil.copymode(path, name)
        else:
            mask = os.umask(0)
            os.umask(mask)
            os.chmod(name, 0o666 & ~mask)
        os.replace(name, path)
    except BaseException:
        os.unlink(name)
        raise


# --- what looks like a person -------------------------------------------------------------------------------------

MAIL = re.compile(r"(?<![A-Za-z0-9_.+-])[A-Za-z0-9_.+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
SAFE_MAIL = re.compile(r"@example\.(?:com|org|net)$", re.I)
PHONE = re.compile(r"(?<![\w+.,-])(?:\+\d[\d ()\u00a0.-]{8,18}\d|8[ \u00a0-]?\(\d{3,5}\)[ \u00a0-]?\d[\d \u00a0-]{4,9}\d)(?![\w])")
FIRST = ("Александр|Алексей|Андрей|Анна|Аня|Антон|Анастасия|Настя|Артём|Борис|Вадим|Валерий|Василий|Вера|Виктор|Виктория|"
         "Виталий|Владимир|Галина|Дарья|Даша|Денис|Дмитрий|Дима|Евгений|Евгения|Екатерина|Катя|Елена|Лена|Иван|Игорь|Илья|"
         "Инна|Ирина|Кирилл|Ксения|Лариса|Людмила|Максим|Марина|Мария|Маша|Михаил|Надежда|Наталья|Наталия|Наташа|Никита|"
         "Николай|Олег|Ольга|Павел|Паша|Полина|Роман|Руслан|Саша|Светлана|Сергей|Софья|Станислав|Степан|Тамара|Татьяна|"
         "Таня|Тимофей|Юлия|Юрий|Яна|Ярослав|Данила")


def stems(names):
    out = []
    for n in names.split("|"):
        if n.endswith(("а", "я")):
            out.append(n[:-1] + "(?:а|я|ы|и|е|у|ю|ой|ей|ою|ею)")
        elif n.endswith(("ий", "ей")):
            out.append(n[:-2] + "(?:ий|ия|ию|ием|ии|ей|ея|ею|еем|ее)")
        else:
            out.append(n + "(?:|а|у|ом|е)")
    return "|".join(out)


CANDIDATE = re.compile(rf"(?<!\w)(?:(?:{stems(FIRST)})[ \u00a0][А-ЯЁ][а-яё]{{2,}}|[А-ЯЁ][а-яё]{{2,}}[ \u00a0](?:{stems(FIRST)})"
                       rf"|[А-ЯЁ][а-яё]+(?:ов|ев|ин|ова|ева|ина|ский|ская|цкий|цкая)[ \u00a0][А-ЯЁ]\.(?:[ \u00a0]?[А-ЯЁ]\.)?)(?!\w)")
# Common first names in Latin script. Words that also have another meaning (Max, Mark, Grant, May) are left out.
LATIN = re.compile(r"(?<![A-Za-z])(?:Aleksandr|Alexander|Aleksej|Alexey|Andrej|Andrey|Anna|Anton|Anastasia|Danila|Daria|Darya|"
                   r"Dariya|Denis|Dmitry|Ekaterina|Elena|Evgeny|Igor|Ilya|Inna|Irina|Ivan|Kirill|Maksim|Maxim|Maria|Mariya|"
                   r"Mikhail|Natalia|Natalya|Nikita|Oleg|Olga|Pavel|Polina|Sergey|Sergei|Stepan|Svetlana|Tamara|Tatiana|"
                   r"Tatyana|Timofey|Vladimir|Yulia|Yuri|"
                   r"Andreas|Andrew|Anthony|Ashley|Barbara|Benjamin|Brandon|Brian|Carlos|Charles|Christine|Christopher|Claudia|"
                   r"Daniel|David|Deborah|Edward|Elizabeth|Emily|Eric|Fernando|Francesco|François|Gary|George|Giovanni|"
                   r"Giuseppe|Gregory|Hans|Heather|Henry|James|Jason|Javier|Jeffrey|Jennifer|Jessica|Johannes|John|Jonathan|"
                   r"José|Joseph|Joshua|Juan|Jürgen|Justin|Karen|Katherine|Kenneth|Kevin|Klaus|Laura|Linda|Lisa|Luca|Manuel|"
                   r"Margaret|Matthew|Matthias|Michael|Michelle|Miguel|Mohamed|Mohammed|Nancy|Nicholas|Nicole|Pablo|Patricia|"
                   r"Patrick|Paul|Pedro|Peter|Philippe|Pierre|Rebecca|Richard|Robert|Ronald|Ryan|Samantha|Samuel|Sandra|Sarah|"
                   r"Sebastian|Sophie|Stefan|Stephanie|Stephen|Steven|Susan|Thomas|Timothy|Wilhelm|William|Wolfgang)"
                   r"[ \u00a0][A-ZÀ-ÖØ-Þ][a-zß-öø-ÿ]+(?![a-zß-öø-ÿ])")
GENERIC_AUTHORS = {"", "Local Administrator", "Administrator", "Author", "Автор", "User", "Unknown", "Unknown Author",
                   "Microsoft Office User", "openpyxl", "python-docx", "Apache POI"}
USER_PATH = re.compile(r"(?i)\\Users\\(?!user\d*\\|Public\\|Default\\|Data\\|u\\)([A-Za-z0-9_.-]+)\\")
PRODUCER_PART = re.compile(r"(?:image|oleObject|Microsoft_\w+?|printerSettings|vbaProject|thumbnail|media|font)\d*\Z", re.I)


# --- findings -----------------------------------------------------------------------------------------------------

class Check:
    """Collects what still identifies a person or an organization. A finding is {kind, part, value}."""

    def __init__(self, rules, paths=(), nesting=None):
        self.rules, self.paths, self.active = rules, paths, rules.active(paths)
        self.nesting = nesting or Nesting()
        self.found = {}

    def add(self, kind, part, value):
        if value and value not in self.rules.allow:
            self.found[kind, part, value] = None

    def result(self):
        return [dict(kind=kind, part=part, value=value) for kind, part, value in self.found]

    def scan(self, text, part=""):
        """What looks like a login, an address, a name or a phone number."""
        for m in PROFILE.finditer(text):
            self.add("user path", part, m[2])
        for m in MAIL.finditer(text):
            if not SAFE_MAIL.search(m[0]):
                self.add("mail", part, m[0])
        for rx in (CANDIDATE, LATIN):
            for m in rx.finditer(text):
                self.add("name?", part, m[0])
        for m in PHONE.finditer(text):
            if 10 <= sum(c.isdigit() for c in m[0]) <= 15:
                self.add("phone?", part, m[0])

    def markup(self, name, data, macros=False):
        xml = read_part(name, data)[2]
        if generic(name, xml) != xml:
            self.add("properties", name, "authors, organization, labels or saved paths")
        if sharepoint(name, xml) != xml:
            self.add("SharePoint ID", name, "document, content type or schema version identifier")
        if accounts(xml) != xml:
            self.add("account ID", name, "identifier of a user account")
        if homes(name, xml) != xml:
            for m in HOME.finditer(xml):
                self.add("user path", name, m[2])
        part = Part(name, cleaned(name, xml), macros)
        for login in part.logins():
            self.add("user path", name, login)
        for _, value in part.authors():
            if value not in GENERIC_AUTHORS and not value.startswith("tc={") and not self.rules.pseudonym(value):
                self.add("author", name, value)
        for package in part.drawings():
            self.nested(name, package, "shapes")
        for value in part.packed.values():
            self.packed(name, value)
        texts = dict.fromkeys(v for keep in part.readings() for v in part.texts(keep))
        for text in readable("\n".join([*texts, *part.labels()])):
            self.scan(text, name)
        before = str(part)
        part.replace(self.active)
        if str(part) != before:
            self.add("dictionary", name, "text the dictionary would replace")
        for value in part.left(self.active):
            self.add("dictionary?", name, value[:200])
        before = str(part)
        part.initials(self.rules.pseudonym)
        if str(part) != before:
            self.add("author", name, "initials of a comment author")

    def binary(self, name, data):
        if PRINTER_PART.search(name) and network_printer(data):
            self.add("printer path", name, "network printer in device settings")
        text = "\0".join((data.decode("utf-8", "replace"), data.decode("utf-16-le", "replace"),
                          data[1:].decode("utf-16-le", "replace")))
        for m in USER_PATH.finditer(text):
            self.add("user path", name, m[1])
        if any(r.sub(text) != text for r in matching(self.active, [text])):
            self.add("dictionary", name, "names inside a binary part: change it in Office")
        if b"\0" not in data[:1000]:
            try:
                self.scan(data.decode("utf-8"), name)
            except UnicodeDecodeError:
                pass

    def packed(self, name, value):
        """Data stored as base64: field data of Word, a query of Excel. It cannot be changed here."""
        data = unpacked(value)
        if not data or is_picture(data):
            return
        start = 8 if data[8:12] == b"PK\3\4" else 0  # Power Query puts two numbers before its package.
        if data[start:start + 4] == b"PK\3\4":
            self.nested(name, data[start:start + int.from_bytes(data[4:8], "little")] if start else data)
        else:
            self.binary(name, data)

    def nested(self, name, data, kind="packages"):
        for hit in package_findings(data, self.rules, self.paths, self.nesting.inside(kind)):
            self.add(hit["kind"], name + "!" + hit["part"] if hit["part"] else name, hit["value"])

    def package(self, raw):
        contents = list(package_parts(raw, self.nesting))
        previews, macros = thumbnails([(info, data) for info, data, _ in contents]), has_macros(contents)
        if zip_comments(raw):
            self.add("properties", "", "a comment of the ZIP archive")
        for info, data, embedded in contents:
            name = info.filename
            stem = name.rpartition("/")[2].partition(".")[0]
            if not is_xml(name) and not PRODUCER_PART.match(stem) and self.rules.text(stem, self.paths) != stem:
                self.add("dictionary", name, "the name of an attachment: rename it in Office")
            if name in previews:
                self.add("thumbnail", name, "preview picture of the first page")
            elif embedded:
                self.nested(name, data)
            elif as_xml(name, data):
                self.markup(name, data, macros)
            elif not is_picture(data):
                self.binary(name, data)


def package_findings(raw, rules, paths=(), nesting=None):
    """What still identifies a person or an organization in an Office package. Empty for a clean one."""
    check = Check(rules, paths, nesting)
    try:
        check.package(raw)
    except UnreadablePackage as exc:
        check.add("unreadable", "", str(exc))
    return check.result()


def summary(hits):
    """Counts by kind. Unlike the findings, they can be shown or logged: no value and no part name is in them."""
    counts = Counter(hit["kind"] for hit in hits)
    return ", ".join(f"{kind} ({counts[kind]})" for kind in sorted(counts))


def unseen(raw, nesting=None):
    """Counts of the parts that no rule can read. They are not findings, a person has to look at them."""
    counts, nesting = Counter(), nesting or Nesting()
    try:
        for info, data, embedded in package_parts(raw, nesting):
            name = info.filename.lower()
            if embedded:
                counts += unseen(data, nesting.inside())
            elif name.startswith("_xmlsignatures/") and "/sig" in name and is_xml(name) and not name.endswith(".rels"):
                counts["signature"] += 1
            elif name.startswith("customxml/") and b"DataMashup" in data[:2000].replace(b"\0", b""):
                counts["Power Query"] += 1
            elif (not data or is_xml(name) or PRINTER_PART.search(name) or name.startswith("docprops/thumbnail.")
                  or name.endswith((".odttf", ".fntdata", ".ttf"))):
                continue
            elif is_picture(data) or name.endswith(PICTURE_NAMES):
                counts["picture"] += 1
            else:
                counts["macros" if "vbaproject" in name else "embedded object"] += 1
    except UnreadablePackage:
        pass  # `package_findings` reports the file.
    return counts


# === shared core: end ===

# --- command line -------------------------------------------------------------------------------------------------

def visible_to_git(path):
    """The dictionary lies in a repository that does not ignore it, so the real names could be committed."""
    try:
        inside = subprocess.run(["git", "-C", str(path.resolve().parent), "check-ignore", "-q", str(path.resolve())],
                                capture_output=True)
        return inside.returncode == 1
    except OSError:
        return False  # No git, nothing to warn about.


def read_package(path):
    assert_not_encrypted(path)
    raw = path.read_bytes()
    if not raw.startswith(b"PK"):
        raise UnreadablePackage("Not an Office package")
    if not any(info.filename == "[Content_Types].xml" for info, _, _ in package_parts(raw, Nesting())):
        raise UnreadablePackage("Not an Office package: no [Content_Types].xml")
    return raw


def run(args, fail):
    """The report and the exit code. Errors go through `fail`, which returns the code."""
    for path in filter(None, (args.input, args.dictionary)):
        if not path.is_file():
            return fail(f"Input not found: {path}", 11, "FileNotFound", path)
    target = args.input
    if args.command == "apply":
        target = args.output
        if target.resolve() == args.input.resolve() or target.exists() and target.samefile(args.input):
            return fail("INPUT and OUTPUT are the same file. Pick a different OUTPUT.", 6, "SelfOverwriteRefused", target)
        if target.suffix.lower() != args.input.suffix.lower():
            return fail("OUTPUT must keep the extension of INPUT.", 2, "UsageError", target)
    try:
        rules = Dictionary(json.loads(args.dictionary.read_text(encoding="utf-8")) if args.dictionary else None)
    except (ValueError, RecursionError) as exc:
        return fail(f"Invalid dictionary: {exc}", 2, "InvalidDictionary", args.dictionary)
    warnings = []
    if args.dictionary and visible_to_git(args.dictionary):
        warnings.append(f"{args.dictionary} holds real names and git does not ignore it.")
        if not args.json_errors:
            sys.stderr.write(f"warning: {warnings[0]}\n")
    try:
        raw = read_package(args.input)
        paths = tuple({p.as_posix(): None for p in (args.input, target)})
        changed = {}
        if args.command == "apply":
            raw, changed = office(raw, rules, paths)
            target.parent.mkdir(parents=True, exist_ok=True)
            save(target, raw)
        hits = package_findings(raw, rules, paths)
    except EncryptedFileError as exc:
        return fail(str(exc), 3, "EncryptedFileError", args.input)
    except UnreadablePackage as exc:
        return fail(f"{args.input}: {exc}. The file was not inspected.", 3, "UnreadablePackage", args.input)
    except BadReplacement as exc:
        return fail(f"{exc}.", 5, "BadReplacement", args.input)
    if rules.text(target.name, paths) != target.name:
        hits.insert(0, dict(kind="file name", part="", value=target.name))
    result = dict(findings=hits, look_at=dict(sorted(unseen(raw).items())), warnings=warnings)
    if args.command == "apply":
        result = dict(output=str(target), changed=sorted(changed), **result)
    try:
        write_json_stdout(result, indent=2)
    except BrokenPipeError:
        return fail("stdout was closed before the report was written", 1, "BrokenPipeError")
    if any(hit["kind"] == "unreadable" for hit in hits):
        return 3
    return 10 if hits else 12 if result["look_at"] else 0


def main(argv: list[str] | None = None) -> int:
    install_human_channel()
    parser = argparse.ArgumentParser(
        prog="office_anonymize", formatter_class=argparse.RawDescriptionHelpFormatter, description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (("check", "Report what still identifies people or organizations."),
                       ("apply", "Write an anonymized copy and report what is left in it.")):
        command = commands.add_parser(name, help=text, description=text)
        command.add_argument("input", type=Path, help="Office file (.docx/.xlsx/.pptx and variants, .vsdx)")
        if name == "apply":
            command.add_argument("output", type=Path, help="Where to write the copy. Same extension as INPUT.")
        command.add_argument("--dictionary", type=Path, metavar="RULES.json",
                             help="Replacements and allowed values. Without it only metadata is cleared.")
        add_json_errors_argument(command)
    args = parser.parse_args(argv)

    def fail(message, code, kind, path=None):
        return report_error(message, code=code, error_type=kind, json_mode=args.json_errors,
                            details={"path": str(path)} if path else None)
    try:
        return run(args, fail)
    except OSError as exc:
        return fail(f"Cannot read or write a file: {exc}", 1, type(exc).__name__, args.input)
    except Exception as exc:  # The text of an unexpected error could quote the document.
        return fail(f"Internal error: {type(exc).__name__}", 1, "InternalError", args.input)


if __name__ == "__main__":
    sys.exit(main())
