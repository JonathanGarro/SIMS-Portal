"""
Automatic product covers.

Members used to be asked to screenshot their own product for its card. Now, when no cover
image is uploaded, the Portal makes one from the file itself:

- PDF: the first page, rendered with pypdfium2 (BSD/Apache licensed).
- PNG, JPG, GIF, WebP, TIFF, BMP: the image itself, downscaled.
- Anything else (or a file that can't be read): a typographic placeholder in the 2.0
  design language: a type-coloured tile with the type icon, the title and the format.

This module only draws images (Pillow in, Pillow out). Storing them is in utils.py.
"""
import io

from PIL import Image, ImageDraw, ImageFont, ImageOps

COVER_WIDTH = 850          # same width as uploaded covers (utils.save_cover_image)
MAX_COVER_HEIGHT = 1400    # very tall pages and images are cropped from the top
PLACEHOLDER_SIZE = (1200, 900)  # 4:3, the card thumbnail ratio, drawn at 2x for sharpness

IMAGE_FORMATS = {'PNG', 'JPG', 'JPEG', 'GIF', 'WEBP', 'TIF', 'TIFF', 'BMP'}

# Categorical data-viz palette from the design language (02-design-language.md 3.2),
# one hue per product type, with a light tint for the background.
TYPE_COLOURS = {
	'Map': ('#3D6FE0', '#E7EEFD'),
	'Infographic': ('#B26F00', '#FFF1D6'),
	'Dashboard': ('#2E9E62', '#E3F4EA'),
	'Mobile Data Collection': ('#8A5CD1', '#F0EAFA'),
	'Assessment': ('#0F9BA8', '#E0F4F6'),
	'Internal Analysis': ('#3D6FE0', '#E7EEFD'),
	'External Report': ('#0F9BA8', '#E0F4F6'),
	'Code Snippet': ('#4A525D', '#EEF0F3'),
}
DEFAULT_COLOURS = ('#4A525D', '#EEF0F3')
TEXT = '#14181F'
MUTED = '#4A525D'


class CoverError(Exception):
	"""The file couldn't be turned into a cover (unreadable, encrypted, empty...)."""


def sniff_kind(data, filename='', file_format=''):
	"""'pdf', 'image' or 'other', from the file's first bytes, then its name and format."""
	head = data[:16] if data else b''
	if head.startswith(b'%PDF'):
		return 'pdf'
	if (head.startswith(b'\x89PNG') or head.startswith(b'\xff\xd8\xff') or head[:6] in (b'GIF87a', b'GIF89a')
			or (head[:4] == b'RIFF' and head[8:12] == b'WEBP') or head[:4] in (b'II*\x00', b'MM\x00*') or head[:2] == b'BM'):
		return 'image'
	ext = (filename.rsplit('.', 1)[-1] if '.' in (filename or '') else '').upper()
	if ext == 'PDF' or (file_format or '').upper() == 'PDF':
		return 'pdf'
	if ext in IMAGE_FORMATS:
		return 'image'
	return 'other'


def _fit(img):
	"""Flatten to RGB on white, scale to COVER_WIDTH (never up) and crop very tall images."""
	img = ImageOps.exif_transpose(img)
	if img.mode in ('RGBA', 'LA', 'P'):
		img = img.convert('RGBA')
		background = Image.new('RGB', img.size, '#FFFFFF')
		background.paste(img, mask=img.split()[-1])
		img = background
	elif img.mode != 'RGB':
		img = img.convert('RGB')
	if img.width > COVER_WIDTH:
		height = max(1, round(img.height * COVER_WIDTH / img.width))
		img = img.resize((COVER_WIDTH, height), Image.Resampling.LANCZOS)
	if img.height > MAX_COVER_HEIGHT:
		img = img.crop((0, 0, img.width, MAX_COVER_HEIGHT))
	return img


def cover_from_pdf(data):
	"""First page of a PDF as an RGB image, COVER_WIDTH wide."""
	import pypdfium2 as pdfium
	try:
		pdf = pdfium.PdfDocument(data)
	except Exception as e:  # pdfium raises its own PdfiumError on broken or encrypted files
		raise CoverError(f'Could not open PDF: {e}') from e
	try:
		if len(pdf) < 1:
			raise CoverError('PDF has no pages')
		page = pdf[0]
		width, _ = page.get_size()
		# render at the size we need instead of a fixed DPI (capped for tiny pages)
		scale = min(max(COVER_WIDTH / max(width, 1), 0.1), 4)
		bitmap = page.render(scale=scale, draw_annots=True)
		img = bitmap.to_pil()
		page.close()
	except CoverError:
		raise
	except Exception as e:
		raise CoverError(f'Could not render PDF: {e}') from e
	finally:
		pdf.close()
	return _fit(img)


def cover_from_image(data):
	"""An uploaded image, downscaled to COVER_WIDTH (the first frame of a GIF)."""
	try:
		img = Image.open(io.BytesIO(data))
		img.seek(0)
		img.load()
	except Exception as e:
		raise CoverError(f'Could not read image: {e}') from e
	return _fit(img)


# --- typographic placeholder ------------------------------------------------------

def _font(size):
	# Pillow (10.1+) ships a scalable sans (Aileron), so this works on any server
	return ImageFont.load_default(size=size)


def _draw_icon(draw, product_type, x, y, s, colour):
	"""The product type's icon, as line art in an s x s box (mirrors v2/icons.html)."""
	w = max(4, s // 14)
	u = s / 24  # icons are drawn on a 24-unit grid

	def p(px, py):
		return (x + px * u, y + py * u)

	def line(*pts):
		draw.line([p(*q) for q in pts], fill=colour, width=w, joint='curve')

	def rect(x0, y0, x1, y1, r=1.5):
		draw.rounded_rectangle([p(x0, y0), p(x1, y1)], radius=r * u, outline=colour, width=w)

	if product_type == 'Map':
		line((9, 4), (3, 6), (3, 20), (9, 18), (15, 20), (21, 18), (21, 4), (15, 6), (9, 4))
		line((9, 4), (9, 18))
		line((15, 6), (15, 20))
	elif product_type in ('Infographic', 'Internal Analysis'):
		line((4, 20), (4, 10))
		line((10, 20), (10, 4))
		line((16, 20), (16, 13))
		line((2, 20), (22, 20))
	elif product_type == 'Dashboard':
		rect(3, 3, 11, 13)
		rect(13, 3, 21, 9)
		rect(13, 11, 21, 21)
		rect(3, 15, 11, 21)
	elif product_type == 'Mobile Data Collection':
		rect(7, 2, 17, 22, 2)
		line((11, 18), (13, 18))
	elif product_type == 'Code Snippet':
		line((8, 7), (3, 12), (8, 17))
		line((16, 7), (21, 12), (16, 17))
	elif product_type == 'External Report':
		line((4, 4), (4, 20), (20, 20), (20, 4), (4, 4))
		line((8, 9), (16, 9))
		line((8, 13), (16, 13))
	else:  # file
		line((14, 3), (5, 3), (5, 21), (19, 21), (19, 8), (14, 3))
		line((14, 3), (14, 8), (19, 8))


def _wrap(draw, text, font, max_width, max_lines):
	"""Greedy word wrap to max_width pixels, ending with an ellipsis if it overflows."""
	words = (text or '').split()
	lines, current = [], ''
	for word in words:
		trial = f'{current} {word}'.strip()
		if draw.textlength(trial, font=font) <= max_width:
			current = trial
			continue
		if current:
			lines.append(current)
		# a single word wider than the line: hard-break it
		while draw.textlength(word, font=font) > max_width and len(word) > 1:
			cut = max(1, int(len(word) * max_width / draw.textlength(word, font=font)) - 1)
			lines.append(word[:cut])
			word = word[cut:]
		current = word
	if current:
		lines.append(current)
	if len(lines) > max_lines:
		lines = lines[:max_lines]
		last = lines[-1]
		while last and draw.textlength(last + '…', font=font) > max_width:
			last = last[:-1]
		lines[-1] = last.rstrip() + '…'
	return lines


def placeholder_cover(title, product_type=None, file_format=None):
	"""A clean typographic cover: type-tinted tile, type icon, title and format."""
	width, height = PLACEHOLDER_SIZE
	accent, tint = TYPE_COLOURS.get(product_type, DEFAULT_COLOURS)
	img = Image.new('RGB', (width, height), tint)
	draw = ImageDraw.Draw(img)
	pad = 88

	# white panel with a type-coloured edge at the inline start
	panel = [pad - 40, pad - 40, width - pad + 40, height - pad + 40]
	draw.rounded_rectangle(panel, radius=36, fill=accent)
	draw.rounded_rectangle([panel[0] + 14, panel[1], panel[2], panel[3]], radius=32, fill='#FFFFFF')

	# icon in a tinted square
	box = 120
	ix, iy = pad + 8, pad + 8
	draw.rounded_rectangle([ix, iy, ix + box, iy + box], radius=24, fill=tint)
	_draw_icon(draw, product_type, ix + 24, iy + 24, box - 48, accent)

	# overline: TYPE · FORMAT
	overline = ' · '.join(x for x in ((product_type or 'Product').upper(), (file_format or '').upper()) if x and x != 'OTHER')
	draw.text((ix + box + 36, iy + box / 2), overline, font=_font(34), fill=MUTED, anchor='lm')

	# title, as large as fits in four lines
	text_width = width - 2 * pad - 16
	title = (title or 'Untitled product').strip()
	for size in (88, 76, 66, 58, 50):
		font = _font(size)
		lines = _wrap(draw, title, font, text_width, 4)
		if len(lines) <= 3 or size == 50:
			break
	line_h = round(size * 1.18)
	ty = height - pad - 8 - line_h * len(lines)
	for i, text in enumerate(lines):
		# a 1px stroke in the same colour gives the regular face a semibold weight
		draw.text((pad + 8, ty + i * line_h), text, font=font, fill=TEXT, stroke_width=1, stroke_fill=TEXT)
	return img


def render_cover(data, filename='', title='', product_type=None, file_format=None):
	"""
	Make a cover for a product file. Returns (image, kind) where kind is 'pdf', 'image'
	or 'placeholder'. Never raises for a bad file: it falls back to the placeholder.
	"""
	kind = sniff_kind(data, filename, file_format)
	try:
		if kind == 'pdf':
			return cover_from_pdf(data), 'pdf'
		if kind == 'image':
			return cover_from_image(data), 'image'
	except CoverError:
		pass
	return placeholder_cover(title, product_type, file_format), 'placeholder'


def encode_cover(img, kind):
	"""(bytes, extension, content type): JPEG for pages and photos, PNG for the flat placeholder."""
	buffer = io.BytesIO()
	if kind == 'placeholder':
		img.save(buffer, format='PNG', optimize=True)
		return buffer.getvalue(), '.png', 'image/png'
	img.save(buffer, format='JPEG', quality=85, optimize=True, progressive=True)
	return buffer.getvalue(), '.jpg', 'image/jpeg'
