"""Изображения: sniff размеров и формата, загрузка и конвертация обложек.

Все функции работают с бинарными данными, без доступа к FB2.
"""
import struct
from io import BytesIO
from pathlib import Path

def _image_dimensions(data):
    """Размеры изображения (width, height) по бинарным данным.

    Сначала пробует Pillow (если установлен), иначе парсит заголовки
    вручную. Возвращает (None, None) при неизвестном формате.
    """
    if not data:
        return (None, None)
    try:
        from PIL import Image
        with Image.open(BytesIO(data)) as im:
            return im.size
    except Exception:
        pass
    return _sniff_image_size(data)

def _image_quality(data):
    """Оценка качества картинки: число пикселей или длина данных.

    Используется для выбора лучшей копии, если в файле есть несколько
    бинарников с одинаковым id.
    """
    w, h = _image_dimensions(data)
    if w and h:
        return w * h
    return len(data) if data else 0

def _sniff_image_size(data):
    """Резервный парсер размеров без Pillow: PNG, GIF, JPEG, WebP, BMP."""
    try:
        if data[:8] == b'\x89PNG\r\n\x1a\n' and len(data) >= 24:
            return struct.unpack('>II', data[16:24])

        if data[:6] in (b'GIF87a', b'GIF89a') and len(data) >= 10:
            return struct.unpack('<HH', data[6:10])

        if data[:2] == b'\xff\xd8':
            return _jpg_size(data)

        if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
            return _webp_size(data)

        if data[:2] == b'BM' and len(data) >= 26:
            w = struct.unpack('<I', data[18:22])[0]
            h = abs(struct.unpack('<i', data[22:26])[0])
            return (w, h)
    except Exception:
        pass
    return (None, None)

def _jpg_size(data):
    i = 2
    n = len(data)
    while i + 9 < n:
        if data[i] != 0xFF:
            i += 1
            continue
        if data[i + 1] == 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker == 0xDA:  # SOS — дальше закодированные данные
            break
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            height = struct.unpack('>H', data[i + 5:i + 7])[0]
            width = struct.unpack('>H', data[i + 7:i + 9])[0]
            return (width, height)
        seg_len = struct.unpack('>H', data[i + 2:i + 4])[0]
        i += 2 + seg_len
    return (None, None)

def _webp_size(data):
    if data[12:16] == b'VP8 ' and len(data) >= 30:
        w = struct.unpack('<H', data[26:28])[0] & 0x3FFF
        h = struct.unpack('<H', data[28:30])[0] & 0x3FFF
        return (w, h)
    if data[12:16] == b'VP8L' and len(data) >= 26 and data[21] == 0x2F:
        bits = struct.unpack('<I', data[22:26])[0]
        return ((bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1)
    if data[12:16] == b'VP8X' and len(data) >= 30:
        w = struct.unpack('<I', data[24:27] + b'\x00')[0] + 1
        h = struct.unpack('<I', data[27:30] + b'\x00')[0] + 1
        return (w, h)
    return (None, None)

# Форматы обложек, которые EPUB-ридеры понимают нативно
COVER_NATIVE_FORMATS = {
    'png': 'image/png',
    'jpg': 'image/jpeg',
    'gif': 'image/gif',
    'webp': 'image/webp',
}

def _sniff_image_format(data):
    """Формат картинки по magic bytes: png/jpg/gif/webp/bmp/avif/heic/tiff или None."""
    if data[:8] == b'\x89PNG\r\n\x1a\n':
        return 'png'
    if data[:2] == b'\xff\xd8':
        return 'jpg'
    if data[:6] in (b'GIF87a', b'GIF89a'):
        return 'gif'
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return 'webp'
    if data[:2] == b'BM' and len(data) >= 26:
        return 'bmp'
    if data[4:8] == b'ftyp':
        blob = data[:64]
        if b'avif' in blob or b'avis' in blob:
            return 'avif'
        if any(b in blob for b in (b'heic', b'heix', b'heim', b'hevc', b'hevm', b'heis')):
            return 'heic'
    if data[:4] in (b'II*\x00', b'MM\x00*'):
        return 'tiff'
    return None


def load_cover_image(path):
    """Читает файл обложки и возвращает (data, content_type).

    PNG/JPEG/GIF/WebP возвращаются как есть — ридеры их понимают.
    Остальные форматы (AVIF, HEIC, BMP, TIFF...) конвертируются через
    Pillow в JPEG (или PNG, если есть прозрачность), так как EPUB-ридеры
    их не поддерживают.
    """
    path = Path(path)
    try:
        data = path.read_bytes()
    except OSError as e:
        raise ValueError(f'не удалось прочитать файл обложки: {e}')

    fmt = _sniff_image_format(data)
    content_type = COVER_NATIVE_FORMATS.get(fmt)
    if content_type:
        w, h = _sniff_image_size(data)
        if w and h:
            return data, content_type

    try:
        from PIL import Image
    except ImportError:
        raise ValueError(
            f'формат "{fmt or "неизвестный"}" нужно конвертировать — установите Pillow: '
            'pip install Pillow')
    try:
        im = Image.open(BytesIO(data))
        im.load()
    except Exception as e:
        hint = ''
        if fmt in ('avif', 'heic'):
            hint = f' ({fmt.upper()} умеет читать Pillow 11.2+: pip install --upgrade Pillow)'
        raise ValueError(f'не удалось открыть картинку "{path.name}": {e}{hint}')

    has_alpha = im.mode in ('RGBA', 'LA') or (im.mode == 'P' and 'transparency' in im.info)
    buf = BytesIO()
    if has_alpha:
        im.convert('RGBA').save(buf, 'PNG', optimize=True)
        return buf.getvalue(), 'image/png'
    im.convert('RGB').save(buf, 'JPEG', quality=90, optimize=True)
    return buf.getvalue(), 'image/jpeg'

