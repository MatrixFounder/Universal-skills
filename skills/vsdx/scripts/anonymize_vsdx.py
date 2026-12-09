#!/usr/bin/env python3
"""Make an anonymized copy of a .vsdx diagram: business text becomes placeholders, structure stays.

Usage:
    python3 -I anonymize_vsdx.py SRC.vsdx DST.vsdx           write the copy, print a summary
    python3 -I anonymize_vsdx.py --verify SRC.vsdx DST.vsdx  check DST against SRC, exit 1 on a defect
    python3 -I anonymize_vsdx.py --scan ORIG_DIR PATH... [--known FILE]
                                                             search files for originals, exit 1 on a hit

A maintainer tool (TASK 032 R11.4-R11.5): the originals never enter the repository, so CI cannot
run --verify or --scan; the maintainer runs both before a fixture is committed.

One mapping per file: the same line always becomes the same placeholder «Текст NNN», so relations
that compare strings (a step's Shape Data `Function` against its lane title) survive.

Replaced:
  * shape text in pages and masters, line by line; line breaks and the run markers
    <cp>/<pp>/<tp>/<fld> stay in place;
  * page names, unless default (Page-1, Страница-1, Лист-1);
  * Shape Data Value cells; Label/Prompt/Format items, layer names, Comment cells, User values with
    Cyrillic and shape names when they are not Microsoft stencil strings (each such case is reported);
  * hyperlink cells;
  * docProps: author, last editor, title, subject, keywords, description, category, company,
    manager and hyperlink base are emptied; every date of core.xml and custom.xml becomes
    2026-01-01T00:00:00Z;
  * a window or template path through a Users folder is emptied.
Removed: every part that a thumbnail relationship points to, whatever its name, docProps/thumbnail.*,
and the relationships and content-type overrides that name a removed part.
Kept: lines without letters of at most 6 characters (step numbers) and the branch words
Да/Нет/Выход/Yes/No.

The copy holds XML parts only. An original with any other part (a picture, an embedded object, a
VBA project) is refused: such a part can carry text that the tool cannot replace. Every XML part is
written anew, so no comment, processing instruction or document type declaration survives.

No mode prints an original string or a path it was given. A line is named by its kind, its length
and its fingerprint: the first 12 hex digits of its SHA-256. A fingerprint stays the same from run
to run, which the --known file relies on; a short line can be recovered from its fingerprint by
trying candidates, so the output is for the maintainer only. A failure prints one line: the reason,
never the file.

--verify does not reuse the transform. It refuses SRC and DST that are one file or equal bytes. It
takes from SRC alone the lines that the copy must not keep: every line of the carriers above, less
the kept lines and the stencil strings. Each must be absent from every part of DST in the five
spellings that --scan uses, by two rules: a line of 3 or more characters anywhere in a value, a
shorter one as a whole line of a value. Then it walks both trees in parallel, allows differences
only in text and in the listed cells, reports a carrier line left unchanged, and checks that the
replacement is one-to-one. A part of DST that is not XML, or that holds a comment, a processing
instruction or a document type declaration, is a problem too. So is residue: a line with a Cyrillic
letter that the pages, windows.xml, comments.xml or docProps of DST keep, unless it is a
placeholder, a kept line, a stencil string, a default page name or a heading of app.xml; it sits in
a carrier that neither the anonymizer nor --verify knows. Masters, themes, styles and validation
rules hold stencil strings and are not searched for residue.

--scan takes the originals from ORIG_DIR and its subdirectories: the file name of every Visio file
(see ORIGINALS), and the lines that --verify takes from each OPC package. It searches each PATH (a
directory: its files, without .git, .venv, node_modules and __pycache__; a ZIP: its parts too,
nested ZIPs to depth 3) and each path itself, by the same two rules, in raw, XML-escaped,
JSON-escaped, NFC and NFD spellings. Values are searched as text: XML text, attributes and comments,
JSON strings, else the decoded file. Binary data is searched as bytes in UTF-8, UTF-16LE, UTF-16BE
and CP1251, by the first rule only. A hit names the file (original names and lines redacted), the
original by its number, the kind, the length and the fingerprint. A string that the maintainer
judged a generic word goes into the --known file by its fingerprint, with a reason that does not
repeat it; the file stays beside the originals. Its matches are counted, not reported. A file or
ZIP member over 64 MiB, a member compressed other than stored or deflated, a ZIP that does not
open, a ZIP nested deeper than 3 and a file that cannot be read are errors: reported, not searched.

Exit codes: 0 done and clean; 1 a problem, a hit, an error, or an input the tool does not process;
2 a usage error, DST naming SRC included.
"""
import argparse
import errno
import filecmp
import hashlib
import io
import json
import os
import posixpath
import re
import stat
import sys
import traceback
import unicodedata
import zipfile
import zlib
import xml.etree.ElementTree as ET
from collections import defaultdict, namedtuple
from pathlib import Path
from urllib.parse import unquote
from xml.sax.saxutils import escape as xml_escape

# `python3 -I` leaves the script's own directory off sys.path; _errors.py sits beside this file.
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import _errors  # noqa: E402

V = '{http://schemas.microsoft.com/office/visio/2012/main}'
CP = '{http://schemas.openxmlformats.org/package/2006/metadata/core-properties}'
DC = '{http://purl.org/dc/elements/1.1/}'
DCT = '{http://purl.org/dc/terms/}'
EP = '{http://schemas.openxmlformats.org/officeDocument/2006/extended-properties}'
VT = '{http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes}'
CT = '{http://schemas.openxmlformats.org/package/2006/content-types}'
THUMBNAIL_REL = '/metadata/thumbnail'      # the end of the thumbnail relationship type
SEP = re.compile(r'([\n\r\u2028\u2029\x0b])')
LINE = re.compile(r'[^\n\r\u2028\u2029\x0b]+')
PLACEHOLDER = re.compile(r'Текст \d{3}')
DEFAULT_PAGE = re.compile(r'(Page|Страница|Лист)-\d+( \(\d+\))?')
CYRILLIC = re.compile('[А-Яа-яЁё]')
USERS_PATH = re.compile(r'[\\/]Users[\\/]')
SHEET_NAME = re.compile(r'Sheet\.\d+')
NAME_SUFFIX = re.compile(r'\.\d+$')
PAGE_OR_MASTER = re.compile(r'visio/(pages/page|masters/master)\d+\.xml')
MASTER_PART = re.compile(r'visio/masters/master\d+\.xml')
KEEP_WORDS = {'да', 'нет', 'выход', 'yes', 'no'}
FIXED_DATE = '2026-01-01T00:00:00Z'
# Strings that Microsoft stencils put into the samples (ru-RU and en-US): kept as they are.
STANDARD = {
    'Стоимость', 'Номер процесса', 'Владелец', 'Функция', 'Дата начала', 'Дата окончания',
    'Состояние', 'Cost', 'Process Number', 'Owner', 'Function', 'Start Date', 'End Date', 'Status',
    'Не начато', 'Выполняется', 'Завершено', 'Отложено', 'Ожидаются сведения', 'Ожидается ввод',
    'Соединительная линия', 'Блок-схема', 'Контейнер', 'Connector', 'Flowchart', 'Container',
    '<no master>', '<образец отсутствует>',
}
SCRUB_CORE = (DC + 'title', DC + 'subject', DC + 'creator', CP + 'keywords', DC + 'description',
              CP + 'lastModifiedBy', CP + 'category')
DATES_CORE = (CP + 'lastPrinted', DCT + 'created', DCT + 'modified')
SCRUB_APP = (EP + 'Company', EP + 'Manager', EP + 'HyperlinkBase')
XML_PARTS = ('.xml', '.rels')
MAX_BYTES = 64 * 1024 * 1024            # a larger file or ZIP member is not read (PERF-27)
MAX_ZIP_DEPTH = 3                       # ZIPs inside ZIPs are opened this deep
ZIP_METHODS = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)     # the methods Visio writes
PRUNE = frozenset({'.git', '.venv', 'node_modules', '__pycache__'})
OPC_ORIGINALS = ('.vsdx', '.vsdm', '.vssx', '.vssm', '.vstx', '.vstm')
ORIGINALS = OPC_ORIGINALS + ('.vsd', '.vss', '.vst', '.vdx', '.vsx', '.vtx')
DOCTYPE = tuple('<!DOCTYPE'.encode(e) for e in ('utf-8', 'utf-16-le', 'utf-16-be'))

Part = namedtuple('Part', 'root namespaces default extras')


class BadInput(Exception):
    """An input the tool does not process. Its message names no original string and no path."""


def fingerprint(secret):
    return hashlib.sha256(secret.encode('utf-8')).hexdigest()[:12]


def _shown(line):
    """How a line is printed: its length and its fingerprint, never the line."""
    return f'{len(line)} chars, sha256 {fingerprint(line)}'


_PLAIN_PART = re.compile(r'[A-Za-z0-9_.\-/\[\]]{1,160}')
_PLAIN_NAME = re.compile(r'[A-Za-z_][\w.\-]{0,63}', re.ASCII)


def show_part(name):
    """A part name as printed: itself when it is plain ASCII, else its length and fingerprint."""
    return name if _PLAIN_PART.fullmatch(name) else f'<part of {_shown(name)}>'


def _local(tag):
    """The local name of an element or attribute as printed; an unusual one is not printed."""
    local = tag.rsplit('}', 1)[-1] if isinstance(tag, str) else ''
    return local if _PLAIN_NAME.fullmatch(local) else 'element'


# ---------------------------------------------------------------- package (read once, write anew)

def read_member(z, info):
    """The bytes of one ZIP member. BadInput, with the reason only, for a member that declares more
    than MAX_BYTES, one compressed other than stored or deflated, and one that does not inflate."""
    if info.file_size > MAX_BYTES:
        raise BadInput(f'over {MAX_BYTES >> 20} MiB')
    if info.compress_type not in ZIP_METHODS:
        raise BadInput(f'compression method {info.compress_type}, not stored or deflated')
    try:
        return z.read(info)
    except (zipfile.BadZipFile, zlib.error, EOFError, OSError, RuntimeError, ValueError,
            NotImplementedError) as exc:
        raise BadInput(f'cannot be read ({type(exc).__name__})') from None


def load_package(path):
    """[(name, bytes)] of the members of a ZIP package in archive order, folders left out."""
    parts, seen = [], set()
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            if info.filename in seen:
                raise BadInput(f'{show_part(info.filename)}: the name occurs twice in the package')
            seen.add(info.filename)
            try:
                parts.append((info.filename, read_member(z, info)))
            except BadInput as exc:
                raise BadInput(f'{show_part(info.filename)}: {exc}') from None
    return parts


def parse_xml(data):
    """One XML part, parsed once: its tree, its namespace declarations, its default namespace and its
    extras. The extras are the text of each comment and processing instruction, and '<!DOCTYPE' for
    a document type declaration: ElementTree keeps none of them in the tree (F33). BadInput when the
    part is not well-formed or declares an encoding expat does not read (shift_jis, an unknown
    name: F16)."""
    namespaces, default, extras = [], None, []
    try:
        events = ET.iterparse(io.BytesIO(data), events=('start-ns', 'comment', 'pi'))
        for event, item in events:
            if event != 'start-ns':
                extras.append(item.text or '')
            elif item[0]:
                namespaces.append(item)
            elif default is None:
                default = item[1]
        root = events.root
    except (ET.ParseError, ValueError, LookupError) as exc:
        raise BadInput(f'not readable XML ({type(exc).__name__})') from None
    if any(marker in data for marker in DOCTYPE):
        extras.append('<!DOCTYPE')
    return Part(root, namespaces, default, extras)


def _parse_part(name, data, side=''):
    try:
        return parse_xml(data)
    except BadInput as exc:
        raise BadInput(f'{side}{show_part(name)}: {exc}') from None


def write_xml(part):
    """Serialize with the part's own prefixes. ElementTree refuses default_namespace when attributes
    are unqualified, so the default namespace is written under a unique prefix and renamed after."""
    for prefix, uri in part.namespaces:
        try:
            ET.register_namespace(prefix, uri)
        except ValueError:          # 'ns0'-style prefixes are ElementTree's own; it numbers them
            pass
    if part.default:
        ET.register_namespace('vsdxdflt', part.default)
    out = ET.tostring(part.root, encoding='UTF-8', xml_declaration=True)
    if part.default:
        out = out.replace(b'<vsdxdflt:', b'<').replace(b'</vsdxdflt:', b'</')
        out = out.replace(b' xmlns:vsdxdflt=', b' xmlns=')
    return _keep_declarations(out, part.namespaces)


def _keep_declarations(out, namespaces):
    """ElementTree declares the prefixes that names use. A prefix that only a value uses
    (mc:Ignorable="v14") goes back onto the root, so the part means what the original meant."""
    uris = defaultdict(set)
    for prefix, uri in namespaces:
        uris[prefix].add(uri)
    start = out.index(b'<', out.index(b'?>') + 2)
    end = out.index(b'>', start)
    if out[end - 1:end] == b'/':
        end -= 1
    head, extra = out[start:end], b''
    for prefix, found in sorted(uris.items()):
        declaration = b' xmlns:' + prefix.encode('utf-8') + b'='
        if len(found) == 1 and prefix != 'xml' and declaration not in head:
            uri = xml_escape(next(iter(found)), {'"': '&quot;'})
            extra += declaration + b'"' + uri.encode('utf-8') + b'"'
    return out[:end] + extra + out[end:]


def _part_key(name):
    """A part name compared as OPC compares it: no leading slash, unescaped, case-insensitive."""
    return unquote(name.lstrip('/')).lower()


def rel_target(rels_name, target):
    """The part name that an internal relationship of the .rels part ``rels_name`` points to."""
    target = target.split('#', 1)[0]
    if not target.startswith('/'):
        source_dir = posixpath.dirname(posixpath.dirname(rels_name))
        target = posixpath.join('/' + source_dir, target)
    return posixpath.normpath(target).lstrip('/')


def _is_thumbnail(rel):
    return (rel.get('Type') or '').endswith(THUMBNAIL_REL)


def thumbnail_parts(names, xml):
    """The parts the copy leaves out: docProps/thumbnail.* and every part that a thumbnail
    relationship of any .rels part points to, whatever its name (F14)."""
    by_key = {_part_key(n): n for n in names}
    out = {n for n in names if n.lower().startswith('docprops/thumbnail.')}
    for name in names:
        if name.endswith('.rels') and name in xml:
            for rel in xml[name].root:
                if _is_thumbnail(rel) and rel.get('TargetMode') != 'External':
                    target = by_key.get(_part_key(rel_target(name, rel.get('Target') or '')))
                    if target is not None:
                        out.add(target)
    return out


def _removed_rel(rels_name, rel, dropped_keys):
    """A relationship the copy leaves out: a thumbnail, or one to a part the copy leaves out."""
    if _is_thumbnail(rel):
        return True
    if rel.get('TargetMode') == 'External':
        return False
    return _part_key(rel_target(rels_name, rel.get('Target') or '')) in dropped_keys


def _removed_override(element, dropped_keys):
    return element.tag == CT + 'Override' and _part_key(element.get('PartName') or '') in dropped_keys


def stencil_names(xml):
    """Names that Microsoft stencils give: of the masters and of the shapes inside them (sub-shapes
    of group masters such as 'Chevron Step'), without the '.N' suffix. A shape name or a Comment
    cell equal to one stays."""
    names = set()
    masters = xml.get('visio/masters/masters.xml')
    if masters is not None:
        for ms in masters.root.iter(V + 'Master'):
            names.update(NAME_SUFFIX.sub('', ms.get(a) or '') for a in ('Name', 'NameU'))
    for name, part in xml.items():
        if MASTER_PART.fullmatch(name):
            for sh in part.root.iter(V + 'Shape'):
                names.update(NAME_SUFFIX.sub('', sh.get(a) or '') for a in ('Name', 'NameU'))
    names.discard('')
    return names


def _same_file(a, b):
    """SRC and DST name one file: the same path, or the same inode (a hard or symbolic link)."""
    try:
        return os.path.samefile(a, b)
    except (OSError, ValueError):
        return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


# ---------------------------------------------------------------- the transform

def keep(core):
    if not any(ch.isalpha() for ch in core):
        return len(core) <= 6
    return core.casefold().strip(' .,:;!?') in KEEP_WORDS


class Mapper:
    def __init__(self):
        self.map = {}
        self.reports = []           # (what, line): printed by kind, length and fingerprint only

    def line(self, core):
        if core not in self.map:
            self.map[core] = f'Текст {len(self.map) + 1:03d}'
        return self.map[core]

    def value(self, s, standard_ok=False, what=None):
        """Map every line of s; keep a line that is empty, kept by `keep`, or (if allowed) standard."""
        if not s:
            return s
        out = []
        for piece in SEP.split(s):
            core = piece.strip()
            if not core or SEP.fullmatch(piece) or keep(core) or (standard_ok and core in STANDARD):
                out.append(piece)
                continue
            if what:
                self.reports.append((what, core))
            lead = piece[:len(piece) - len(piece.lstrip())]
            trail = piece[len(piece.rstrip()):]
            out.append(lead + self.line(core) + trail)
        return ''.join(out)


def text_segments(t):
    """(element, 'text'|'tail') slots of a <Text> element, in document order."""
    segs = [(t, 'text')]
    for child in t:
        if child.tag == V + 'fld':
            segs.append((child, 'text'))
        segs.append((child, 'tail'))
    return segs


def scrub_text(t, m):
    segs = text_segments(t)
    chunks = [getattr(e, a) or '' for e, a in segs]
    plain = ''.join(chunks)
    owner = [i for i, c in enumerate(chunks) for _ in c]
    replace = {}                      # start index of a line core -> (end index, placeholder)
    pos = 0
    for piece in SEP.split(plain):
        if piece and not SEP.fullmatch(piece):
            core = piece.strip()
            if core and not keep(core) and core not in STANDARD:
                start = pos + len(piece) - len(piece.lstrip())
                replace[start] = (start + len(core), m.line(core))
        pos += len(piece)
    if not replace:
        return False
    out = [[] for _ in segs]
    i = 0
    while i < len(plain):
        if i in replace:
            end, new = replace[i]
            out[owner[i]].append(new)
            i = end
            continue
        out[owner[i]].append(plain[i])
        i += 1
    for (e, a), pieces, old in zip(segs, out, chunks):
        new = ''.join(pieces)
        if new != old:
            setattr(e, a, new if new or getattr(e, a) is not None else None)
    return True


def cell(row, name):
    for c in row.findall(V + 'Cell'):
        if c.get('N') == name:
            return c
    return None


def set_v(c, new):
    if c is not None and c.get('V') is not None and new != c.get('V'):
        c.set('V', new)


def scrub_visio_part(root, m, master_names, text=True):
    if text:
        for t in root.iter(V + 'Text'):
            scrub_text(t, m)
    for sec in root.iter(V + 'Section'):
        kind = sec.get('N')
        for row in sec.findall(V + 'Row'):
            if kind == 'Property':
                c = cell(row, 'Value')
                if c is not None and c.get('U') in (None, '', 'STR'):   # typed values stay typed
                    set_v(c, m.value(c.get('V')))
                for name in ('Label', 'Prompt'):
                    c = cell(row, name)
                    if c is not None:
                        set_v(c, m.value(c.get('V'), True, f'Shape Data {name}'))
                c = cell(row, 'Format')
                if c is not None and c.get('V'):
                    set_v(c, ';'.join(m.value(x, True, 'Shape Data Format') for x in c.get('V').split(';')))
            elif kind == 'User':
                for name in ('Value', 'Prompt'):
                    c = cell(row, name)
                    v = c.get('V') if c is not None else None
                    if v and (CYRILLIC.search(v) or any(x.strip() in m.map for x in SEP.split(v))):
                        set_v(c, m.value(v, True, f'User {name}'))
            elif kind == 'Layer':
                for name in ('Name', 'NameUniv'):
                    c = cell(row, name)
                    if c is not None:
                        set_v(c, m.value(c.get('V'), True, 'layer name'))
            elif kind in ('Hyperlink', 'Field'):
                for c in row.findall(V + 'Cell'):
                    if c.get('N') in ('Address', 'SubAddress', 'Description', 'ExtraInfo', 'Value'):
                        if c.get('V') and any(ch.isalpha() for ch in c.get('V')):
                            set_v(c, m.value(c.get('V'), False, f'{kind} {c.get("N")}'))
    for c in root.iter(V + 'Cell'):           # a ScreenTip that names the master stays
        if c.get('N') == 'Comment' and c.get('V') not in master_names:
            set_v(c, m.value(c.get('V'), True, 'Comment cell'))
    for c in root.iter(V + 'Cell'):
        v = c.get('V')
        if v and any(x.strip() in m.map for x in SEP.split(v)):
            set_v(c, m.value(v, True))
    for s in root.iter(V + 'Shape'):
        for a in ('Name', 'NameU'):
            n = s.get(a)
            if n and not SHEET_NAME.fullmatch(n) and NAME_SUFFIX.sub('', n) not in master_names:
                s.set(a, m.value(n, True, 'shape name'))


def page_order(names):
    """visio/pages/pages.xml first, then page parts and masters in name order, then the rest."""
    def rank(n):
        if n == 'visio/pages/pages.xml':
            return (0, n)
        if n.startswith('visio/pages/page'):
            return (1, len(n), n)
        if n.startswith('visio/masters/'):
            return (2, len(n), n)
        return (3, n)
    return sorted(names, key=rank)


def anonymize(src, dst):
    """Write the anonymized copy of SRC to DST; return the Mapper. Each part of SRC is read and
    parsed once (PERF-28); every XML part of the copy is written anew (F33). BadInput, and no DST,
    when DST is SRC or when SRC holds a part that is not XML and not a thumbnail (S-25)."""
    if _same_file(src, dst):
        raise BadInput('DST is SRC: the original is not overwritten')
    package = load_package(src)
    names = [name for name, _ in package]
    xml = {name: _parse_part(name, data) for name, data in package if name.endswith(XML_PARTS)}
    dropped = thumbnail_parts(names, xml)
    other = [name for name in names if name not in xml and name not in dropped]
    if other:
        raise BadInput(f'{len(other)} part(s) of SRC are not XML, {show_part(other[0])} the first: '
                       'a picture, an embedded object or a VBA project can carry text that the '
                       'anonymizer cannot replace; remove them in Visio and save again')
    m = Mapper()
    master_names = stencil_names(xml)       # before any text changes
    order = page_order([name for name in names if name not in dropped])
    prescrubbed = set()
    for name in order:                      # pre-pass: numbering follows page order
        if name == 'visio/pages/pages.xml':
            for pg in xml[name].root.iter(V + 'Page'):
                for a in ('Name', 'NameU'):
                    if pg.get(a) and not DEFAULT_PAGE.fullmatch(pg.get(a)):
                        m.value(pg.get(a))
        elif PAGE_OR_MASTER.fullmatch(name):
            for t in xml[name].root.iter(V + 'Text'):
                scrub_text(t, m)
            prescrubbed.add(name)
    dropped_keys = {_part_key(name) for name in dropped}
    page_names = {}
    for name in order:
        root = xml[name].root
        if name == 'visio/pages/pages.xml':
            for p in root.iter(V + 'Page'):
                for a in ('Name', 'NameU'):
                    old = p.get(a)
                    if old and not DEFAULT_PAGE.fullmatch(old):
                        p.set(a, m.value(old))
                        page_names[old] = p.get(a)
            scrub_visio_part(root, m, master_names)
        elif name.startswith('visio/') and name.endswith('.xml'):
            scrub_visio_part(root, m, master_names, text=name not in prescrubbed)
            if name == 'visio/windows.xml':
                for w in root.iter(V + 'Window'):
                    if USERS_PATH.search(w.get('Document') or ''):
                        w.set('Document', '')
        elif name == 'docProps/core.xml':
            for e in root:
                if e.tag in SCRUB_CORE and e.text:
                    e.text = ''
                elif e.tag in DATES_CORE and e.text:
                    e.text = FIXED_DATE
        elif name == 'docProps/app.xml':
            for e in root:
                if e.tag in SCRUB_APP and e.text:
                    e.text = ''
                elif e.tag == EP + 'Template' and USERS_PATH.search(e.text or ''):
                    e.text = ''
            for s in root.iter(VT + 'lpstr'):
                if s.text in page_names:
                    s.text = page_names[s.text]
        elif name == 'docProps/custom.xml':
            for s in root.iter(VT + 'lpwstr'):
                s.text = m.value(s.text, False, 'custom property')
            for s in root.iter(VT + 'filetime'):
                if s.text:
                    s.text = FIXED_DATE
        elif name.endswith('.rels'):
            for r in list(root):
                if _removed_rel(name, r, dropped_keys):
                    root.remove(r)
        elif name == '[Content_Types].xml':
            for o in list(root):
                if _removed_override(o, dropped_keys):
                    root.remove(o)
    out = {name: write_xml(xml[name]) for name in order}
    with zipfile.ZipFile(dst, 'w', zipfile.ZIP_DEFLATED) as zout:
        for name in names:
            if name in out:
                zi = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                zi.compress_type = zipfile.ZIP_DEFLATED
                zout.writestr(zi, out[name])
    return m


# ---------------------------------------------------------------- verification (independent)

SHORT = 3            # R11.4: a line this long or longer is searched anywhere in a value
LINK_CELLS = ('Address', 'SubAddress', 'Description', 'ExtraInfo', 'Value')
PROPERTY_KINDS = {'Value': 'Shape Data value', 'Label': 'Shape Data label',
                  'Prompt': 'Shape Data prompt', 'Format': 'Shape Data format'}
# The parts that hold the user's content. Masters, themes, styles and validation rules hold
# stencil strings, which the copy keeps by design; they are not searched for residue.
USER_PARTS = re.compile(r'visio/pages/(pages|page\d+)\.xml|visio/(windows|comments)\.xml'
                        r'|docProps/(core|app|custom)\.xml')


def lines(s):
    return [p for p in SEP.split(s or '') if not SEP.fullmatch(p)]


def must_replace(core):
    """A line that the copy must not keep: not empty, not kept by `keep`, not a stencil string and
    not already a placeholder."""
    return bool(core) and not keep(core) and core not in STANDARD and not PLACEHOLDER.fullmatch(core)


def owned_values(name, root, master_names):
    """(kind, element, slot) of every value of one SRC part that the anonymizer replaces (R11.5),
    taken from the documented carriers, not from the transform. slot: None for the text of a <Text>
    element with its fields, '' for the element text, else an attribute name."""
    out = []
    if name == 'visio/pages/pages.xml':
        for p in root.iter(V + 'Page'):
            for a in ('Name', 'NameU'):
                if p.get(a) and not DEFAULT_PAGE.fullmatch(p.get(a)):
                    out.append(('page name', p, a))
    if name.startswith('visio/') and name.endswith('.xml'):
        out.extend(('shape text', t, None) for t in root.iter(V + 'Text'))
        for sec in root.iter(V + 'Section'):
            kind = sec.get('N')
            for row in sec.findall(V + 'Row'):
                for c in row.findall(V + 'Cell'):
                    n, v = c.get('N'), c.get('V')
                    if not v:
                        continue
                    if kind == 'Property' and n in PROPERTY_KINDS:
                        if n != 'Value' or c.get('U') in (None, '', 'STR'):
                            out.append((PROPERTY_KINDS[n], c, 'V'))
                    elif kind == 'User' and n in ('Value', 'Prompt') and CYRILLIC.search(v):
                        out.append((f'User {n.lower()}', c, 'V'))
                    elif kind == 'Layer' and n in ('Name', 'NameUniv'):
                        out.append(('layer name', c, 'V'))
                    elif kind in ('Hyperlink', 'Field') and n in LINK_CELLS and any(
                            ch.isalpha() for ch in v):
                        out.append((f'{kind.lower()} cell', c, 'V'))
        for c in root.iter(V + 'Cell'):
            if c.get('N') == 'Comment' and c.get('V') and c.get('V') not in master_names:
                out.append(('comment cell', c, 'V'))
        for s in root.iter(V + 'Shape'):
            for a in ('Name', 'NameU'):
                v = s.get(a)
                if v and not SHEET_NAME.fullmatch(v) and NAME_SUFFIX.sub('', v) not in master_names:
                    out.append(('shape name', s, a))
        if name == 'visio/windows.xml':
            for w in root.iter(V + 'Window'):
                if USERS_PATH.search(w.get('Document') or ''):
                    out.append(('window document path', w, 'Document'))
    elif name == 'docProps/core.xml':
        out.extend(('document property', e, '') for e in root if e.tag in SCRUB_CORE and e.text)
    elif name == 'docProps/app.xml':
        for e in root:
            if e.tag in SCRUB_APP and e.text:
                out.append(('document property', e, ''))
            elif e.tag == EP + 'Template' and USERS_PATH.search(e.text or ''):
                out.append(('template path', e, ''))
    elif name == 'docProps/custom.xml':
        out.extend(('custom property', s, '') for s in root.iter(VT + 'lpwstr') if s.text)
    return out


def residue(name, part, master_names):
    """The Cyrillic lines that a part holding the user's content keeps, less the placeholders, the
    kept lines, the stencil strings, the default page names and the headings of docProps/app.xml
    (F15). Such a line sits in a carrier that neither the anonymizer nor owned_values knows."""
    if not USER_PARTS.fullmatch(name):
        return set()
    headings = set()
    for h in part.root.iter(EP + 'HeadingPairs'):
        headings.update(id(x) for x in h.iter())
    out = set()
    for e in part.root.iter():
        values = [e.tail, *e.attrib.values()] + ([] if id(e) in headings else [e.text])
        for value in values:
            for line in lines(value):
                core = line.strip()
                if (CYRILLIC.search(core) and must_replace(core) and not DEFAULT_PAGE.fullmatch(core)
                        and NAME_SUFFIX.sub('', core) not in master_names):
                    out.add(core)
    return out


def slot_value(element, slot):
    if slot is None:
        return ''.join(element.itertext())
    if slot == '':
        return element.text or ''
    return element.get(slot) or ''


def slot_lines(kind, value):
    if kind == 'Shape Data format':
        return [line for item in value.split(';') for line in lines(item)]
    return lines(value)


def verify(src, dst):
    """Check DST as an anonymized copy of SRC without reusing the transform (F15).

    Returns (problems, replacements, required, replaced): the problems (LEAK, RESIDUE and
    structural ones), none of which quotes a string; the number of one-to-one replacements seen;
    the lines that SRC requires absent from DST, each with its kind; and the lines seen
    replaced."""
    if _same_file(src, dst):
        return ['SRC and DST are the same file'], 0, {}, set()
    if filecmp.cmp(src, dst, shallow=False):
        return ['DST is a byte copy of SRC'], 0, {}, set()
    source, copy = load_package(src), load_package(dst)
    sx = {name: _parse_part(name, data, 'SRC ') for name, data in source
          if name.endswith(XML_PARTS)}
    problems, dx = [], {}
    for name, data in copy:
        if not name.endswith(XML_PARTS):
            problems.append(f'{show_part(name)}: not an XML part')
            continue
        try:
            dx[name] = parse_xml(data)
        except BadInput as exc:
            problems.append(f'{show_part(name)}: {exc}')
            continue
        if dx[name].extras:
            problems.append(f'{show_part(name)}: holds a comment, a processing instruction or a '
                            'document type declaration')
    names = [name for name, _ in source]
    dropped = thumbnail_parts(names, sx)
    expected = [name for name in names if name not in dropped]
    got = [name for name, _ in copy]
    if got != expected:
        want, have = set(expected), set(got)
        missing = [n for n in expected if n not in have]
        extra = [n for n in got if n not in want]
        listed = ', '.join(show_part(n) for n in (missing + extra)[:5])
        problems.append(f'part list differs: {len(missing)} missing, {len(extra)} extra'
                        + (f' ({listed})' if listed else ', in another order'))
    master_names = stencil_names(sx)
    owned = {name: owned_values(name, part.root, master_names) for name, part in sx.items()}
    required = {}
    for name in sorted(owned):
        for kind, element, slot in owned[name]:
            for line in slot_lines(kind, slot_value(element, slot)):
                if must_replace(line.strip()):
                    required.setdefault(line.strip(), kind)
    pairs, replaced = {}, set()

    def pair(a, b, where):
        """a -> b must be a one-to-one replacement of whole lines."""
        la, lb = lines(a), lines(b)
        if len(la) != len(lb) or SEP.findall(a or '') != SEP.findall(b or ''):
            problems.append(f'{where}: line structure differs')
            return
        for x, y in zip(la, lb):
            if x == y:
                continue
            cx, cy = x.strip(), y.strip()
            if not PLACEHOLDER.fullmatch(cy) or x[:len(x) - len(x.lstrip())] != y[:len(y) - len(y.lstrip())]:
                became = cy if PLACEHOLDER.fullmatch(cy) else f'another line ({_shown(cy)})'
                problems.append(f'{where}: a line ({_shown(cx)}) became {became}')
                continue
            if pairs.setdefault(cx, cy) != cy:
                problems.append(f'{where}: a line ({_shown(cx)}) maps to {pairs[cx]} and {cy}')
            replaced.add(cx)

    dropped_keys = {_part_key(name) for name in dropped}
    for name in expected:
        if name not in sx or name not in dx:
            continue
        a, b = sx[name].root, dx[name].root
        part = show_part(name)
        if name.endswith('.rels'):
            kept = [(r.tag, r.attrib) for r in a if not _removed_rel(name, r, dropped_keys)]
            if kept != [(r.tag, r.attrib) for r in b]:
                problems.append(f'{part}: relationships differ beyond the removed parts')
            continue
        if name == '[Content_Types].xml':
            kept = [(o.tag, o.attrib) for o in a if not _removed_override(o, dropped_keys)]
            if kept != [(o.tag, o.attrib) for o in b]:
                problems.append(f'{part}: content types differ beyond the removed parts')
            continue
        ea, eb = list(a.iter()), list(b.iter())
        if [e.tag for e in ea] != [e.tag for e in eb]:
            problems.append(f'{part}: element structure differs')
            continue
        in_text = set()
        for t in a.iter(V + 'Text'):
            in_text.update(id(x) for x in t.iter())
        for x, y in zip(ea, eb):
            where = f'{part}:{_local(x.tag)}'
            if x.tag == V + 'Text':
                pair(''.join(x.itertext()), ''.join(y.itertext()), where)
            elif id(x) not in in_text and (x.text or '') != (y.text or ''):
                if name == 'docProps/core.xml' and x.tag in SCRUB_CORE and not (y.text or ''):
                    replaced.update(l.strip() for l in lines(x.text) if l.strip())
                elif name == 'docProps/core.xml' and x.tag in DATES_CORE and y.text == FIXED_DATE:
                    pass
                elif name == 'docProps/custom.xml' and x.tag == VT + 'filetime' and y.text == FIXED_DATE:
                    pass
                elif name == 'docProps/app.xml' and x.tag in SCRUB_APP and not (y.text or ''):
                    replaced.update(l.strip() for l in lines(x.text) if l.strip())
                elif (name == 'docProps/app.xml' and x.tag == EP + 'Template' and not (y.text or '')
                      and USERS_PATH.search(x.text or '')):
                    replaced.update(l.strip() for l in lines(x.text) if l.strip())
                else:
                    pair(x.text, y.text, where)
            if set(x.attrib) != set(y.attrib):
                problems.append(f'{where}: attribute names differ')
                continue
            if x.tag == V + 'Window' and x.get('Document') and y.get('Document') == '':
                replaced.update(l.strip() for l in lines(x.get('Document')) if l.strip())
            for k in x.attrib:
                if x.get(k) == y.get(k):
                    continue
                ok = ((x.tag == V + 'Cell' and k == 'V')
                      or (x.tag in (V + 'Shape', V + 'Page') and k in ('Name', 'NameU'))
                      or (x.tag == V + 'Window' and k == 'Document' and y.get(k) == ''))
                if not ok:
                    problems.append(f'{where} @{_local(k)}: changed, which the anonymizer never does')
                elif x.tag == V + 'Cell' and x.get('N') == 'Format':
                    items_x, items_y = x.get(k).split(';'), y.get(k).split(';')
                    if len(items_x) != len(items_y):
                        problems.append(f'{where}@Format: item structure differs')
                    for p, q in zip(items_x, items_y):
                        pair(p, q, where + '@Format')
                elif k != 'Document':
                    pair(x.get(k), y.get(k), f'{where}@{_local(k)}')
        twin = {id(x): y for x, y in zip(ea, eb)}
        for kind, x, slot in owned[name]:        # a carrier line left as it was (F15)
            before = slot_lines(kind, slot_value(x, slot))
            after = slot_lines(kind, slot_value(twin[id(x)], slot))
            if len(before) == len(after):        # else pair() reported the line structure
                for p, q in zip(before, after):
                    if p == q and must_replace(p.strip()):
                        problems.append(f'{part}: {kind} not replaced, {_shown(p.strip())}')
    inverse = {}
    for cx, cy in pairs.items():
        if inverse.setdefault(cy, cx) != cx:
            problems.append(f'placeholder {cy} stands for two lines ({_shown(inverse[cy])}; '
                            f'{_shown(cx)})')
    needles = Needles()
    for core, kind in required.items():
        needles.add(core, (kind, core))
    for name, data in copy:
        found = find(needles, name, data, dx.get(name))
        for kind, core in sorted(found, key=lambda origin: (origin[0], fingerprint(origin[1]))):
            problems.append(f'LEAK: {kind}, {_shown(core)}, still in {show_part(name)}')
    for name, part in dx.items():           # a LEAK line is not counted twice
        for core in sorted(residue(name, part, master_names) - required.keys(), key=fingerprint):
            problems.append(f'RESIDUE: {show_part(name)} keeps a Cyrillic line that no carrier '
                            f'replaces, {_shown(core)}')
    return problems, len(pairs), required, replaced


# ---------------------------------------------------------------- search (prints no original string)

STEP = 3             # the stride of a _Finder trie; SHORT, so every searched form fills one step
BYTE_ENCODINGS = ('utf-8', 'utf-16-le', 'utf-16-be', 'cp1251')


def spellings(secret):
    """The forms a string takes in a file: raw, XML-escaped, JSON-escaped, NFC and NFD."""
    out = set()
    for form in {unicodedata.normalize('NFC', secret), unicodedata.normalize('NFD', secret)}:
        out.update({form, xml_escape(form, {'"': '&quot;', "'": '&apos;'}),
                    json.dumps(form)[1:-1], json.dumps(form, ensure_ascii=False)[1:-1]})
    return out


def _unit_class(units):
    """A regular-expression class of single characters, or of single bytes."""
    if isinstance(next(iter(units)), bytes):
        return b'[' + b''.join(re.escape(u) for u in sorted(units)) + b']'
    return '[' + ''.join(re.escape(u) for u in sorted(units)) + ']'


class _Finder:
    """First offsets of many literal forms (all str, or all bytes) in one blob of the same type.

    A candidate offset is one whose next three units can start a form: one compiled class finds
    those in C, so a blob without candidates costs no Python step per character (PERF-20). At a
    candidate, a trie keyed by STEP units at a time leads to the forms that can start there: forms
    that share a long prefix (the JSON escapes of Cyrillic text all begin with \\u04) cost one
    lookup per STEP units, not one comparison per form."""

    def __init__(self, forms):
        self.root = {}
        heads = (set(), set(), set())
        for form, origin in forms:
            node = self.root
            for k in range(0, len(form) - STEP + 1, STEP):
                node = node.setdefault(form[k:k + STEP], {})
            node.setdefault(None, []).append((form, origin))
            for k, head in enumerate(heads):
                head.add(form[k:k + 1])
        first, second, third = (_unit_class(head) for head in heads)
        if isinstance(first, bytes):
            pattern = first + b'(?=' + second + third + b')'
        else:
            pattern = first + '(?=' + second + third + ')'
        self.candidates = re.compile(pattern)

    def search(self, blob):
        hits, root = {}, self.root
        for match in self.candidates.finditer(blob):
            i = j = match.start()
            node = root
            while True:
                node = node.get(blob[j:j + STEP])
                if node is None:
                    break
                j += STEP
                for form, origin in node.get(None, ()):
                    if origin not in hits and blob.startswith(form, i):
                        hits[origin] = i
        return hits


def _finders(items):
    """A _Finder per group of (group key, form, origin): a group shares a type and a script, so
    its candidate class stays narrow."""
    groups = defaultdict(list)
    for key, form, origin in items:
        groups[key].append((form, origin))
    return {key: _Finder(forms) for key, forms in groups.items()}


def _merge(hits, more):
    for origin, offset in more.items():
        if offset < hits.get(origin, offset + 1):
            hits[origin] = offset


class Needles:
    """Strings to find, each in all its spellings. A string of SHORT or more characters is found
    anywhere in a value; a shorter one only as a whole line of a value, and only in text."""

    def __init__(self):
        self.long = []                     # [(spelling, origin)]
        self.short = defaultdict(list)     # spelling -> [origin]
        self.count = 0
        self._text = self._bytes = None

    def add(self, secret, origin):
        """``origin`` identifies the string in a hit; the string itself is never printed. A spelling
        shorter than SHORT (NFC can compose three code points into two) is searched as a short
        string is."""
        self.count += 1
        self._text = self._bytes = None
        for form in spellings(secret):
            if len(secret) >= SHORT and len(form) >= SHORT:
                self.long.append((form, origin))
            else:
                self.short[form].append(origin)

    def search(self, blob):
        """{origin: offset of its first occurrence} in a str. An ASCII blob is searched for the
        ASCII spellings only."""
        if self._text is None:
            self._text = _finders((form.isascii(), form, origin) for form, origin in self.long)
        hits, plain = {}, blob.isascii()
        for ascii_only, finder in self._text.items():
            if ascii_only or not plain:
                _merge(hits, finder.search(blob))
        if self.short:
            for line in LINE.finditer(blob):
                origins = self.short.get(line.group().strip())
                if origins:
                    _merge(hits, dict.fromkeys(origins, line.start()))
        return hits

    def search_bytes(self, data):
        """{origin: byte offset of its first occurrence} of the long strings in bytes, encoded in
        each of BYTE_ENCODINGS; the data is not decoded (PERF-25)."""
        if self._bytes is None:
            items = {}
            for form, origin in self.long:
                seen = set()
                for encoding in BYTE_ENCODINGS:
                    try:
                        encoded = form.encode(encoding)
                    except UnicodeEncodeError:
                        continue
                    if encoded not in seen:
                        seen.add(encoded)
                        items[((encoding, encoded[0] < 0x80), encoded, origin)] = None
            self._bytes = _finders(items)
        hits = {}
        for finder in self._bytes.values():
            _merge(hits, finder.search(data))
        return hits


def _json_strings(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for k, v in node.items():
            yield k
            yield from _json_strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from _json_strings(v)


def xml_values(part):
    """The values of an XML part (R11.4: element text, tails and attribute values, not markup), then
    the text of its comments and processing instructions."""
    out = []
    for e in part.root.iter():
        out.append(e.text or '')
        out.append(e.tail or '')
        out.extend(e.attrib.values())
    out.extend(part.extras)
    return out


def _places(text, hits):
    """', value line N' of each hit, counted in one pass over the text (PERF-26)."""
    out, line, at = {}, 1, 0
    for origin, offset in sorted(hits.items(), key=lambda hit: hit[1]):
        line += text.count('\n', at, offset)
        at = offset
        out[origin] = f', value line {line}'
    return out


def find(needles, name, data, parsed=None):
    """{origin: place} of the needles in one file or part. XML is searched in its values and
    comments, JSON in its strings, other text as decoded; binary data (a NUL in the first 8 KiB),
    text that is not UTF-8 and a part with a document type declaration as bytes as well."""
    text, as_bytes = None, False
    if name.endswith(XML_PARTS):
        if parsed is None:
            try:
                parsed = parse_xml(data)
            except BadInput:
                parsed = None
        if parsed is not None:
            text = '\n'.join(xml_values(parsed))
            as_bytes = '<!DOCTYPE' in parsed.extras
    if text is None and name.endswith('.json'):
        try:
            text = '\n'.join(_json_strings(json.loads(data.decode('utf-8'))))
        except (ValueError, UnicodeDecodeError, RecursionError):
            text = None
    if text is None:
        if b'\0' in data[:8192]:
            as_bytes = True
        else:
            try:
                text = data.decode('utf-8')
            except UnicodeDecodeError:
                text, as_bytes = data.decode('utf-8', 'replace'), True
    out = _places(text, needles.search(text)) if text is not None else {}
    if as_bytes:
        for origin, offset in needles.search_bytes(data).items():
            out.setdefault(origin, f', byte {offset}')
    return out


# ---------------------------------------------------------------- scan

def read_known(path):
    """Hash prefixes (8 to 64 hex digits) of the --known file; '#' starts a comment."""
    known = set()
    for number, line in enumerate(Path(path).read_text(encoding='utf-8').splitlines(), 1):
        entry = line.split('#', 1)[0].split()
        if not entry:
            continue
        if not re.fullmatch(r'[0-9a-f]{8,64}', entry[0]):
            raise BadInput(f'--known: line {number}: not a SHA-256 prefix of 8 to 64 hex digits')
        known.add(entry[0])
    return known


def _walk(top, errors):
    """The files under the directory ``top`` in sorted order. PRUNE directories are not entered
    (PERF-27); a symbolic link is listed, not followed; an unreadable directory goes to errors."""
    def failed(exc):
        errors.append((str(exc.filename or top), exc.strerror or type(exc).__name__))
    for root, dirs, files in os.walk(top, onerror=failed):
        links = [d for d in dirs if os.path.islink(os.path.join(root, d))]
        dirs[:] = sorted(d for d in dirs if d not in PRUNE and d not in links)
        for name in sorted(files + [d for d in links if d not in PRUNE]):
            yield Path(root, name)


def _originals(orig_dir):
    """The Visio files under ORIG_DIR and its subdirectories, in path order (F12, F13)."""
    top = Path(orig_dir)
    if not stat.S_ISDIR(top.stat().st_mode):
        raise NotADirectoryError(errno.ENOTDIR, os.strerror(errno.ENOTDIR))
    errors = []
    found_ = [f for f in _walk(top, errors) if f.suffix.lower() in ORIGINALS and f.is_file()]
    if errors:
        raise BadInput(f'--scan: {len(errors)} folder(s) under ORIG_DIR cannot be read')
    return sorted(found_)


def required_lines(path):
    """The lines that --verify requires absent from a copy of the original at ``path``."""
    xml = {name: _parse_part(name, data) for name, data in load_package(path)
           if name.endswith(XML_PARTS)}
    master_names = stencil_names(xml)
    out = set()
    for name, part in xml.items():
        for kind, element, slot in owned_values(name, part.root, master_names):
            out.update(line.strip() for line in slot_lines(kind, slot_value(element, slot))
                       if must_replace(line.strip()))
    return out


def _is_zip(data):
    return zipfile.is_zipfile(io.BytesIO(data))


def _targets(paths):
    """(where, name, bytes, is_part, error) of every file under the PATHs and of every part of a ZIP
    among them, nested ZIPs to MAX_ZIP_DEPTH. bytes is None when error says why it was not read. A
    symbolic link is read as its link text, which is what git stores; its target is not followed."""
    for top in map(Path, paths):
        if top.is_dir() and not top.is_symlink():
            errors = []
            for f in _walk(top, errors):
                yield from _file_targets(f)
            for where, reason in errors:
                yield where, Path(where).name, None, False, reason
        else:
            yield from _file_targets(top)


def _file_targets(f):
    where, data, error = str(f), None, None
    try:
        if f.is_symlink():
            data = os.fsencode(os.readlink(f))
        else:
            st = f.stat()
            if not stat.S_ISREG(st.st_mode):
                error = 'not a regular file, not searched'
            elif st.st_size > MAX_BYTES:
                error = f'over {MAX_BYTES >> 20} MiB, not searched'
            else:
                data = f.read_bytes()
    except OSError as exc:
        error = exc.strerror or type(exc).__name__
    except MemoryError:
        error = 'does not fit in memory, not searched'
    yield where, f.name, data, False, error
    if data is not None and not f.is_symlink() and _is_zip(data):
        yield from _zip_targets(where, data, 1)


def _zip_targets(where, data, depth):
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, ValueError, EOFError,
            NotImplementedError) as exc:
        yield where, posixpath.basename(where), None, depth > 1, (
            f'a ZIP that does not open ({type(exc).__name__}): its parts are not searched')
        return
    with z:
        for info in z.infolist():
            if info.is_dir():
                continue
            part, member, error = f'{where}:{info.filename}', None, None
            try:
                member = read_member(z, info)
            except BadInput as exc:
                error = f'{exc}, not searched'
            except MemoryError:
                error = 'does not fit in memory, not searched'
            yield part, info.filename, member, True, error
            if member is not None and _is_zip(member):
                if depth >= MAX_ZIP_DEPTH:
                    yield part, info.filename, None, True, (
                        f'a ZIP nested deeper than {MAX_ZIP_DEPTH}: its parts are not searched')
                else:
                    yield from _zip_targets(part, member, depth + 1)


def _path_hits(where, needles):
    """The hits of the needles in a path (F35) and the path as printed: every occurrence of every
    spelling of a string found in it becomes a token, and occurrences that overlap become one. A
    short string counts as a whole path component or as a component's stem."""
    parts = [p for p in re.split(r'[/\\:]', where) if p]
    found_ = needles.search('\n'.join([where] + parts + [posixpath.splitext(p)[0] for p in parts]))
    spans = []
    for number, kind, secret in found_:
        token = f'<original {number} {"name" if kind == "file name" else "line"}>'
        for form in spellings(secret):
            at = where.find(form)
            while at >= 0:
                spans.append((at, at + len(form), token))
                at = where.find(form, at + 1)
    pieces, end = [], 0
    for start, stop, token in sorted(spans):
        if start >= end:
            pieces += [where[end:start], token]
        end = max(end, stop)
    shown = ''.join(pieces) + where[end:]
    return shown, {(number, f'{kind} in a path', secret): '' for number, kind, secret in found_}


def scan(orig_dir, paths, known=frozenset()):
    """Hits of the originals' names and lines in ``paths`` and in the paths themselves (R11.4).

    Returns (hits, counts, errors). A hit names where it is, the original by its number and the
    kind, never the string; a string whose hash starts with an entry of ``known`` is counted under
    'known', not reported. An error is a file, a part or an original that was not read."""
    originals = _originals(orig_dir)
    if not originals:
        raise BadInput('--scan: ORIG_DIR and its subdirectories hold no Visio file ('
                       + ' '.join(ORIGINALS) + '), so there is nothing to search for')
    needles, errors = Needles(), []
    for number, original in enumerate(originals, start=1):
        for name in {original.name, original.stem}:
            needles.add(name, (number, 'file name', name))
        if original.suffix.lower() not in OPC_ORIGINALS:
            continue                       # a binary or XML-2003 drawing gives its name only
        try:
            content = required_lines(original)
        except Exception as exc:           # noqa: BLE001 -- the original's lines stay unknown
            errors.append(f'original {number}: {_reason(exc)}')
            continue
        for secret in sorted(content):
            needles.add(secret, (number, 'replaced line', secret))
    digests, by_length = {}, defaultdict(set)
    for entry in known:
        by_length[len(entry)].add(entry)

    def digest(secret):                    # once per string, whatever the size of --known
        if secret not in digests:
            digests[secret] = hashlib.sha256(secret.encode('utf-8')).hexdigest()
        return digests[secret]

    def known_entry(secret):
        d = digest(secret)
        return next((d[:n] for n, entries in by_length.items() if d[:n] in entries), None)

    hits, seen, matched_known = [], 0, set()
    counts = {'originals': len(originals), 'strings': needles.count, 'files': 0, 'parts': 0,
              'known matches': 0}
    for where, name, data, is_part, error in _targets(paths):
        seen += 1
        shown, found_ = _path_hits(where, needles)
        if error is None:
            counts['parts' if is_part else 'files'] += 1
            try:
                found_.update(find(needles, name, data))
            except (MemoryError, RecursionError):
                error = 'does not fit in memory, not searched'
        if error is not None:
            errors.append(f'{shown}: {error}')
        for (number, kind, secret), place in sorted(
                found_.items(), key=lambda hit: (hit[0][0], hit[0][1], digest(hit[0][2]))):
            entry = known_entry(secret)
            if entry is not None:
                counts['known matches'] += 1
                matched_known.add(entry)
                continue
            hits.append(f'{shown}: original {number}, {kind}, {len(secret)} chars, sha256 '
                        f'{digest(secret)[:12]}{place}')
    if not seen:
        raise BadInput('--scan: the PATHs hold no file to search')
    counts['known strings'] = len(matched_known)
    counts['unused known entries'] = len(set(known) - matched_known)
    return hits, counts, errors


# ---------------------------------------------------------------- command line

def _reason(exc):
    """One line for a failure, naming no original string and no path (F10, F16)."""
    if isinstance(exc, BadInput):
        return str(exc)
    if isinstance(exc, OSError):
        return f'{type(exc).__name__}: {exc.strerror or "a file cannot be read or written"}'
    if isinstance(exc, (zipfile.BadZipFile, zipfile.LargeZipFile)):
        return f'{type(exc).__name__}: not a ZIP package, or a damaged one'
    if isinstance(exc, MemoryError):
        return 'MemoryError: the input does not fit in memory'
    here = os.path.realpath(__file__)
    lines_ = [f.lineno for f in traceback.extract_tb(exc.__traceback__)
              if os.path.realpath(f.filename) == here]
    at = f' at line {lines_[-1]}' if lines_ else ''
    return f'{type(exc).__name__}{at}: the message is withheld, it may quote the input'


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="anonymize_vsdx.py",
        description="Make an anonymized copy of a .vsdx diagram, verify a copy against its "
                    "original, or scan files for what the originals hold. Text lines become "
                    "numbered placeholders; structure stays. No mode prints an original string.",
        usage="%(prog)s [--verify] SRC DST | %(prog)s --scan ORIG_DIR PATH [PATH ...] [--known FILE]")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--verify", action="store_true",
                      help="check DST against SRC instead of writing it; exit 1 on a defect")
    mode.add_argument("--scan", action="store_true",
                      help="search each PATH for the file names and replaced lines of the "
                           "originals under ORIG_DIR; exit 1 on a hit or an error")
    parser.add_argument("ARGS", nargs="+", metavar="SRC DST | ORIG_DIR PATH",
                        help="the original and its copy; with --scan, the originals' directory "
                             "and the files or directories to search")
    parser.add_argument("--known", metavar="FILE",
                        help="with --scan: SHA-256 prefixes of strings judged generic words, one "
                             "per line; their matches are counted, not reported")
    return parser


def main(argv=None) -> int:
    _errors.install_human_channel()
    parser = build_parser()
    args = parser.parse_intermixed_args(argv)   # --known may stand between the PATHs
    if args.scan and len(args.ARGS) < 2:
        parser.error("--scan needs ORIG_DIR and at least one PATH")
    if not args.scan and len(args.ARGS) != 2:
        parser.error("SRC and DST are required")
    if args.known and not args.scan:
        parser.error("--known needs --scan")
    if not args.scan and not args.verify and _same_file(*args.ARGS):
        parser.error("DST names SRC: the original would be overwritten")
    try:
        if args.scan:
            known = read_known(args.known) if args.known else frozenset()
            hits, counts, errors = scan(args.ARGS[0], args.ARGS[1:], known)
            print(f"scan: {counts['originals']} originals, {counts['strings']} strings, "
                  f"{counts['files']} files, {counts['parts']} ZIP parts: {len(hits)} hit(s); "
                  f"{counts['known strings']} known string(s) matched {counts['known matches']} "
                  f"time(s); {counts['unused known entries']} known entr(ies) matched nothing; "
                  f"{len(errors)} error(s)")
            for h in hits:
                print("  ", h)
            for e in errors:
                print("   error:", e)
            return 1 if hits or errors else 0
        src, dst = args.ARGS
        if args.verify:
            problems, replacements, required, _replaced = verify(src, dst)
            print(f"verify: {replacements} replaced lines checked, {len(required)} original lines "
                  f"searched, {len(problems)} problem(s)")
            for p in problems[:50]:
                print("  ", p)
            if len(problems) > 50:
                print(f"   and {len(problems) - 50} more")
            return 1 if problems else 0
        m = anonymize(src, dst)
    except Exception as exc:    # noqa: BLE001 -- one line, no traceback: it could quote the input
        print(f"anonymize_vsdx.py: {_reason(exc)}", file=sys.stderr)
        return 1
    reports = sorted(set(m.reports))
    print(f"anonymized: {len(m.map)} distinct lines replaced, {len(reports)} reported")
    for what, line in reports:
        print(f"   reported: {what}, {_shown(line)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
