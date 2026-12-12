"""Read-only, paginated previews for originals and tester uploads."""
import codecs
import os
import re
import shutil
import subprocess
import sys
import threading
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree as ET

from material_storage import Fault

TEXT_CHUNK = 64 * 1024
PAGE_CHARS = 24 * 1024
XML_LIMIT = 12 * 1024**2
PREVIEW_SLOTS = threading.BoundedSemaphore(2)
TEXT_EXT = set('txt md markdown csv tsv json jsonl ndjson xml yaml yml html htm srt vtt rtf svg log tex bib py js css'.split())


def invalid(message):
    return Fault(422, 'invalid_preview', message)


def inline_type(file, row):
    file.seek(0)
    sig = file.read(64)
    file.seek(0)
    ext = row['format'].lower().lstrip('.')
    if ext in ('jpg','jpeg') and sig.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if ext == 'png' and sig.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if ext == 'gif' and sig[:6] in (b'GIF87a', b'GIF89a'):
        return 'image/gif'
    if ext == 'webp' and sig.startswith(b'RIFF') and sig[8:12] == b'WEBP':
        return 'image/webp'
    if ext == 'pdf' and b'%PDF-' in sig:
        return 'application/pdf'
    if ext in ('mp4','m4v','m4a','mov') and sig[4:8] == b'ftyp':
        return 'audio/mp4' if ext == 'm4a' else ('video/quicktime' if ext == 'mov' else 'video/mp4')
    if ext == 'mp3' and (sig.startswith(b'ID3') or (len(sig)>1 and sig[0]==255 and sig[1]&0xe0==0xe0)):
        return 'audio/mpeg'
    if ext == 'wav' and sig[:4] == b'RIFF' and sig[8:12] == b'WAVE':
        return 'audio/wav'
    if ext in ('ogg','oga','ogv') and sig.startswith(b'OggS'):
        return 'video/ogg' if ext == 'ogv' else 'audio/ogg'
    if ext == 'webm' and sig.startswith(b'\x1a\x45\xdf\xa3'):
        return 'video/webm'
    return None


def tool(binary, flags, file):
    exe = shutil.which(binary)
    if not exe:
        raise invalid('服务器缺少此格式的预览工具。')
    file.seek(0)
    linux = sys.platform.startswith('linux')
    cmd = [exe, *flags, '/proc/self/fd/0' if linux else '/dev/fd/0']
    env = dict(PATH=os.defpath, LANG='C', HOME='/tmp')
    if sys.platform == 'darwin':
        for prefix in ('/opt/homebrew', '/usr/local'):
            fonts = Path(prefix, 'etc/fonts/fonts.conf')
            if fonts.is_file():
                env['FONTCONFIG_FILE'] = str(fonts)
                break
    if linux:
        # Poppler sees its input on stdin. No mount contains the archive, service configuration or database.
        bubble = shutil.which('bwrap')
        limits = shutil.which('prlimit')
        if not bubble or not limits:
            raise invalid('此服务器未配置隔离的文档预览环境。')
        mounts = []
        for path in ('/usr', '/bin', '/lib', '/lib64', '/etc/fonts', '/var/cache/fontconfig'):
            if Path(path).exists():
                mounts.extend(('--ro-bind', path, path))
        cmd = [limits, '--as=335544320', '--cpu=15', '--fsize=16777216', '--',
               bubble, '--unshare-all', '--die-with-parent', '--new-session', *mounts,
               '--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp', '--chdir', '/tmp', '--', *cmd]
    if not PREVIEW_SLOTS.acquire(timeout=3):
        raise Fault(429,'preview_busy','其他资料正在生成预览，请稍后重试。')
    try:
        run = subprocess.run(cmd, stdin=file, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             timeout=19, env=env, check=False)
    except (OSError, subprocess.TimeoutExpired):
        raise invalid('这份资料暂时无法转换为预览，可下载原件。') from None
    finally:
        PREVIEW_SLOTS.release()
    if run.returncode:
        raise invalid('文件可能已加密、损坏或过于复杂，可下载原件查看。')
    return run.stdout


def pdf_image(file, row, page):
    if inline_type(file,row) != 'application/pdf':
        raise invalid('该资料没有 PDF 页面。')
    image = tool('pdftoppm', ['-f',str(page),'-l',str(page),'-singlefile','-scale-to','1500','-jpeg'], file)
    if not image.startswith(b'\xff\xd8'):
        raise invalid('此页无法生成预览。')
    return image


def text_encoding(sample):
    for prefix,encoding in ((codecs.BOM_UTF32_LE,'utf-32-le'),(codecs.BOM_UTF32_BE,'utf-32-be'),
                            (codecs.BOM_UTF16_LE,'utf-16-le'),(codecs.BOM_UTF16_BE,'utf-16-be')):
        if sample.startswith(prefix):
            return encoding
    for encoding in ('utf-8', 'gb18030'):
        try:
            codecs.getincrementaldecoder(encoding)().decode(sample, final=False)
            return encoding
        except UnicodeError:
            pass
    return 'utf-8'


def text_part(file, offset, size, encoding):
    if offset > size:
        raise invalid('正文位置超出文件范围。')
    file.seek(offset)
    chunk = file.read(TEXT_CHUNK)
    final = offset + len(chunk) >= size
    decoder = codecs.getincrementaldecoder(encoding)(errors='replace')
    text = decoder.decode(chunk, final=final)
    consumed = len(chunk) - len(decoder.getstate()[0])
    return {'kind':'text','text':text.removeprefix('\ufeff') if not offset else text,
            'next_offset':None if final else offset + consumed,'truncated':not final}


def paged_text(text, page):
    pages = max(1,(len(text)+PAGE_CHARS-1)//PAGE_CHARS)
    if not 1 <= page <= pages:
        raise invalid('页码超出范围。')
    return {'kind':'text', 'text':text[(page-1)*PAGE_CHARS:page*PAGE_CHARS],
            'page':page, 'pages':pages}


class ArticleText(HTMLParser):
    block = {'p','div','br','li','tr','h1','h2','h3','h4','blockquote','section','article','hr'}
    hidden = {'script','style','head','noscript'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.pieces = []
        self.depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.hidden:
            self.depth += 1
        if not self.depth and tag in self.block:
            self.pieces.append('\n')

    def handle_endtag(self, tag):
        if tag in self.hidden and self.depth:
            self.depth -= 1
        if not self.depth and tag in self.block:
            self.pieces.append('\n')

    def handle_data(self, data):
        if not self.depth:
            self.pieces.append(data)

    def article(self, text):
        self.feed(text)
        self.close()
        return re.sub(r'\n\s*\n+', '\n\n', ''.join(self.pieces)).strip()


def xml(archive, name):
    item = archive.getinfo(name)
    if item.file_size > XML_LIMIT:
        raise invalid('文档内部章节过大，请下载原件。')
    with archive.open(item) as src:
        raw = src.read(XML_LIMIT + 1)
    if len(raw)>XML_LIMIT or b'<!ENTITY' in raw.upper():
        raise invalid('此文档的 XML 结构不支持在线转换。')
    return ET.fromstring(raw)


def paragraphs(root):
    return '\n'.join(''.join(p.itertext()) for p in root.iter() if p.tag.rsplit('}',1)[-1] in ('p','h'))


def archive_preview(file, ext, page):
    # Check the end record before ZipFile materializes an untrusted central directory.
    end = zipfile._EndRecData(file)
    if not end or end[zipfile._ECD_ENTRIES_TOTAL] > 50000 or end[zipfile._ECD_SIZE] > 12 * 1024**2:
        raise invalid('压缩目录过大或已损坏，请下载原件。')
    with zipfile.ZipFile(file) as archive:
        names = archive.namelist()
        if ext == 'docx':
            root = xml(archive,'word/document.xml')
            return paged_text(paragraphs(root), page)
        if ext in ('odt','ods','odp'):
            return paged_text(paragraphs(xml(archive,'content.xml')), page)
        pattern = {'xlsx':r'xl/worksheets/sheet(\d+)\.xml','pptx':r'ppt/slides/slide(\d+)\.xml'}.get(ext)
        if pattern:
            numbered = sorted((int(m[1]),name) for name in names if (m:=re.fullmatch(pattern,name)))
            if not 1 <= page <= len(numbered):
                raise invalid('该文档没有此工作表或幻灯片。')
            root = xml(archive, numbered[page-1][1])
            if ext == 'pptx':
                text = paragraphs(root)
            else:
                strings = []
                if 'xl/sharedStrings.xml' in names:
                    strings = [''.join(si.itertext()) for si in xml(archive,'xl/sharedStrings.xml')]
                lines=[]
                for row in root.iterfind('.//{*}row'):
                    cells=[]
                    for cell in row.findall('{*}c'):
                        value=cell.findtext('{*}v',default='')
                        if cell.get('t')=='s' and value.isdigit() and int(value)<len(strings):
                            value=strings[int(value)]
                        if cell.get('t')=='inlineStr':
                            value=''.join(cell.itertext())
                        cells.append(cell.get('r','')+' '+value)
                    lines.append('\t'.join(cells))
                text='\n'.join(lines)
            return {'kind':'text','text':text,'page':page,'pages':len(numbered)}
        if ext == 'epub':
            # The spine, rather than the ZIP filename order, defines an EPUB's reading order.
            import posixpath
            from urllib.parse import unquote
            rootfile = xml(archive,'META-INF/container.xml').find('.//{*}rootfile')
            package = rootfile.get('full-path') if rootfile is not None else ''
            opf = xml(archive,package)
            items = {i.get('id'): posixpath.normpath(posixpath.join(posixpath.dirname(package),
                     unquote(i.get('href','')).split('#')[0])) for i in opf.iterfind('.//{*}manifest/{*}item')
                     if i.get('media-type') in ('application/xhtml+xml','text/html')}
            chapters = [items[s.get('idref')] for s in opf.iterfind('.//{*}spine/{*}itemref') if s.get('idref') in items]
            if not 1 <= page <= len(chapters):
                raise invalid('该电子书没有此章节。')
            item=archive.getinfo(chapters[page-1])
            if item.file_size > XML_LIMIT:
                raise invalid('电子书章节过大，可下载原件。')
            raw=archive.read(item)
            return {'kind':'text','text':ArticleText().article(raw.decode(text_encoding(raw[:8192]),errors='replace')),
                    'page':page,'pages':len(chapters)}
        entries = archive.infolist()
        pages = max(1,(len(entries)+149)//150)
        if not 1<=page<=pages:
            raise invalid('目录页码超出范围。')
        text='\n'.join(f'{i.filename}\t{i.file_size:,} 字节' for i in entries[(page-1)*150:page*150])
        return {'kind':'text','text':text,'page':page,'pages':pages,'message':'压缩包目录'}


def describe(file, row, url, *, offset=0, page=1):
    mime = inline_type(file, row)
    ext = row['format'].lower().lstrip('.')
    if mime == 'application/pdf':
        if shutil.which('pdfinfo') and shutil.which('pdftoppm'):
            info = tool('pdfinfo', [], file)
            pages = re.search(rb'^Pages:\s+(\d+)',info,re.M)
            if not pages or not 1 <= page <= int(pages[1]):
                raise invalid('PDF 页码无效。')
            return {'kind':'image','url':url+'?page='+str(page),'page':page,'pages':int(pages[1])}
        return {'kind':'unavailable','message':'服务器暂时无法生成 PDF 页图，可下载原件查看。'}
    if mime:
        return {'kind':mime.partition('/')[0],'url':url}
    if ext in ('docx','xlsx','pptx','epub','odt','ods','odp','zip'):
        try:
            return archive_preview(file, ext, page)
        except (KeyError, zipfile.BadZipFile, ET.ParseError, OSError, ValueError, RuntimeError) as err:
            raise invalid('文件结构无法解析，可下载原件查看。') from err
    sample = file.read(8192)
    encoding = text_encoding(sample)
    if ext in ('html','htm','xhtml') and row['size'] <= 4*1024**2:
        file.seek(0)
        return paged_text(ArticleText().article(file.read().decode(encoding,errors='replace')),page)
    if ext in TEXT_EXT or encoding.startswith(('utf-16','utf-32')) or (sample and b'\x00' not in sample
            and all(b>=32 or b in (9,10,13) for b in sample)):
        return text_part(file, offset, row['size'], encoding)
    if ext == 'doc' and shutil.which('antiword'):
        return paged_text(tool('antiword', [], file).decode('utf-8',errors='replace'),page)
    return {'kind':'unavailable','message':'此格式暂不支持在线排版，可下载原件查看。'}
