//! A printable parts list: every part and colour of a build as a PDF grid of thumbnails with
//! quantity, name, colour and part number.
//!
//! The PDF is written by hand (standard Helvetica, Flate-compressed RGB thumbnails), so it needs
//! no extra dependencies and opens in any viewer.

use ldraw::Library;
use miniz_oxide::deflate::compress_to_vec_zlib;
use std::fmt::Write as _;

/// One part/colour lot of the list.
#[derive(Clone, Debug)]
pub struct Item {
    /// LDraw part file ("3001.dat").
    pub part: String,
    /// LDraw colour code.
    pub color: i32,
    pub quantity: usize,
    /// Part description ("Brick 2 x 4").
    pub name: String,
    /// Colour name ("light bluish gray").
    pub color_name: String,
    pub rgb: [u8; 3],
}

// US Letter, in points.
const PAGE_W: f32 = 612.0;
const PAGE_H: f32 = 792.0;
const MARGIN: f32 = 36.0;
const COLS: usize = 5;
const GAP: f32 = 8.0;
const PAD: f32 = 5.0;
const THUMB: f32 = 84.0;
const THUMB_PX: u32 = 280;
const TEXT_H: f32 = 56.0;
const HEADER_H: f32 = 52.0;
const FOOTER_H: f32 = 18.0;
const CELL_H: f32 = PAD + THUMB + TEXT_H;

const INK: [f32; 3] = [0.12, 0.12, 0.13];
const GREY: [f32; 3] = [0.45, 0.46, 0.48];
const RULE: [f32; 3] = [0.84, 0.85, 0.87];

/// Lay out `items` (sorted by colour, then name) and render the PDF. `hidden` are lots no one
/// can see from outside the model; they follow on pages of their own, under a heading.
/// `progress(done, total)` is called as thumbnails are drawn.
pub fn pdf(
    lib: &Library,
    title: &str,
    subtitle: &str,
    items: &[Item],
    hidden: &[Item],
    progress: &dyn Fn(usize, usize),
) -> Result<Vec<u8>, String> {
    let sorted = |list: &[Item]| {
        let mut list = list.to_vec();
        list.sort_by(|a, b| {
            a.color_name
                .to_lowercase()
                .cmp(&b.color_name.to_lowercase())
                .then(a.name.to_lowercase().cmp(&b.name.to_lowercase()))
                .then(a.part.cmp(&b.part))
        });
        list
    };
    let mut items = sorted(items);
    let seen = items.len();
    items.extend(sorted(hidden));
    let svc = crate::shots::service()?;
    let mut doc = Pdf::new();
    let mut images = Vec::with_capacity(items.len());
    for (i, it) in items.iter().enumerate() {
        progress(i, items.len());
        let img = svc
            .thumbnail_on(lib, &it.part, ldraw::Color(it.color), THUMB_PX, [255, 255, 255])
            .ok()
            .map(|t| doc.image(t.width, t.height, &rgb_on_white(&t.pixels)));
        images.push(img);
    }
    progress(items.len(), items.len());

    let cell_w = (PAGE_W - 2.0 * MARGIN - GAP * (COLS - 1) as f32) / COLS as f32;
    let rows_for = |top: f32| (((PAGE_H - MARGIN - FOOTER_H) - top + GAP) / (CELL_H + GAP)).floor().max(1.0) as usize;
    // (top of the grid, lots on the page, heading drawn above the grid)
    let mut pages: Vec<(f32, std::ops::Range<usize>, Option<bool>)> = Vec::new();
    let mut at = 0;
    while at < seen || pages.is_empty() {
        let first = pages.is_empty();
        let top = MARGIN + if first { HEADER_H } else { 14.0 };
        let n = (rows_for(top) * COLS).min(seen - at);
        pages.push((top, at..at + n, first.then_some(false)));
        at += n;
    }
    let mut first_hidden = true;
    while at < items.len() {
        let top = MARGIN + if first_hidden { HEADER_H } else { 14.0 };
        let n = (rows_for(top) * COLS).min(items.len() - at);
        pages.push((top, at..at + n, first_hidden.then_some(true)));
        first_hidden = false;
        at += n;
    }
    let hidden_pieces: usize = items[seen..].iter().map(|it| it.quantity).sum();
    let total = pages.len();
    for (p, (top, range, heading)) in pages.into_iter().enumerate() {
        let mut c = Content::default();
        match heading {
            Some(false) => {
                c.text(MARGIN, MARGIN + 18.0, Font::Bold, 18.0, INK, &fit(title, Font::Bold, 18.0, PAGE_W - 2.0 * MARGIN));
                c.text(MARGIN, MARGIN + 34.0, Font::Regular, 9.0, GREY, &fit(subtitle, Font::Regular, 9.0, PAGE_W - 2.0 * MARGIN));
                c.line(MARGIN, MARGIN + 42.0, PAGE_W - MARGIN, MARGIN + 42.0, RULE, 0.75);
            }
            Some(true) => {
                c.text(MARGIN, MARGIN + 18.0, Font::Bold, 15.0, INK, "Hidden inside the model");
                let note = format!(
                    "{hidden_pieces} {} that can't be seen from outside the finished model, so their colour doesn't show.",
                    if hidden_pieces == 1 { "piece" } else { "pieces" }
                );
                c.text(MARGIN, MARGIN + 34.0, Font::Regular, 9.0, GREY, &fit(&note, Font::Regular, 9.0, PAGE_W - 2.0 * MARGIN));
                c.line(MARGIN, MARGIN + 42.0, PAGE_W - MARGIN, MARGIN + 42.0, RULE, 0.75);
            }
            None => {
                let running = if range.start >= seen { format!("{title} · hidden inside") } else { format!("{title} · parts list") };
                c.text(MARGIN, MARGIN + 6.0, Font::Regular, 7.5, GREY, &fit(&running, Font::Regular, 7.5, PAGE_W - 2.0 * MARGIN));
            }
        }
        for (k, i) in range.enumerate() {
            let (col, row) = (k % COLS, k / COLS);
            let x = MARGIN + col as f32 * (cell_w + GAP);
            let y = top + row as f32 * (CELL_H + GAP);
            cell(&mut c, x, y, cell_w, &items[i], images[i]);
        }
        let foot = PAGE_H - MARGIN + 4.0;
        let label = format!("Page {} of {total}", p + 1);
        c.text(PAGE_W - MARGIN - width(&label, Font::Regular, 7.5), foot, Font::Regular, 7.5, GREY, &label);
        c.text(MARGIN, foot, Font::Regular, 7.5, GREY, "Made with SuperBrick");
        doc.page(c.0);
    }
    Ok(doc.finish(title))
}

fn cell(c: &mut Content, x: f32, y: f32, w: f32, it: &Item, image: Option<usize>) {
    c.rect_stroke(x, y, w, CELL_H, RULE, 0.6);
    if let Some(im) = image {
        c.image(im, x + (w - THUMB) / 2.0, y + PAD, THUMB, THUMB);
    }
    let tx = x + PAD;
    let tw = w - 2.0 * PAD;
    let qty = y + PAD + THUMB + 12.0;
    c.text(tx, qty, Font::Bold, 11.0, INK, &format!("{}×", it.quantity));
    for (k, l) in wrap(&it.name, Font::Regular, 7.5, tw, 2).iter().enumerate() {
        c.text(tx, qty + 10.0 + 8.8 * k as f32, Font::Regular, 7.5, INK, l);
    }
    // Colour and part number sit at the same height whether the name took one line or two.
    let mut ty = qty + 29.6;
    let sw = 6.5;
    c.rect_fill(tx, ty - sw + 0.5, sw, sw, it.rgb.map(|v| v as f32 / 255.0));
    c.rect_stroke(tx, ty - sw + 0.5, sw, sw, GREY, 0.3);
    c.text(tx + sw + 3.0, ty, Font::Regular, 7.0, INK, &fit(&it.color_name, Font::Regular, 7.0, tw - sw - 3.0));
    ty += 9.0;
    let id = format!("{} · colour {}", it.part.trim_end_matches(".dat"), it.color);
    c.text(tx, ty, Font::Regular, 6.5, GREY, &fit(&id, Font::Regular, 6.5, tw));
}

/// Composite sRGB RGBA pixels over white, as packed RGB.
fn rgb_on_white(rgba: &[u8]) -> Vec<u8> {
    let mut out = Vec::with_capacity(rgba.len() / 4 * 3);
    for p in rgba.chunks_exact(4) {
        let a = p[3] as u32;
        for &v in &p[..3] {
            out.push(((v as u32 * a + 255 * (255 - a)) / 255) as u8);
        }
    }
    out
}

#[derive(Clone, Copy)]
enum Font {
    Regular,
    Bold,
}

/// Helvetica advance widths (1/1000 em) for ASCII 32..=126.
const HELVETICA: [u16; 95] = [
    278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278, // space../
    556, 556, 556, 556, 556, 556, 556, 556, 556, 556, // 0-9
    278, 278, 584, 584, 584, 556, 1015, // :..@
    667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667,
    944, 667, 667, 611, // A-Z
    278, 278, 278, 469, 556, 333, // [..`
    556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500,
    722, 500, 500, 500, // a-z
    334, 260, 334, 584, // {..~
];

fn char_width(ch: char) -> u16 {
    match ch {
        ' '..='~' => HELVETICA[ch as usize - 32],
        '×' => 584,
        '·' => 278,
        '°' => 400,
        '…' | '—' => 1000,
        '–' => 556,
        '‘' | '’' => 222,
        '“' | '”' => 333,
        _ => 556,
    }
}

fn width(s: &str, font: Font, size: f32) -> f32 {
    // Bold runs a little wider than regular for letters; digits and symbols match.
    let k = match font {
        Font::Regular => 1.0,
        Font::Bold => 1.06,
    };
    s.chars().map(|c| char_width(c) as f32).sum::<f32>() * size / 1000.0 * k
}

/// `s` cut to `max` points wide, with an ellipsis when it had to be cut.
fn fit(s: &str, font: Font, size: f32, max: f32) -> String {
    if width(s, font, size) <= max {
        return s.to_string();
    }
    let mut out = String::new();
    for ch in s.chars() {
        let mut t = out.clone();
        t.push(ch);
        t.push('…');
        if width(&t, font, size) > max {
            break;
        }
        out.push(ch);
    }
    format!("{}…", out.trim_end())
}

/// Word-wrap `s` into at most `lines` lines of `max` points; the last line is cut with an ellipsis.
fn wrap(s: &str, font: Font, size: f32, max: f32, lines: usize) -> Vec<String> {
    let mut out: Vec<String> = Vec::new();
    let mut cur = String::new();
    let words: Vec<&str> = s.split_whitespace().collect();
    for (i, w) in words.iter().enumerate() {
        let t = if cur.is_empty() { w.to_string() } else { format!("{cur} {w}") };
        if width(&t, font, size) <= max || cur.is_empty() {
            cur = t;
            continue;
        }
        out.push(std::mem::take(&mut cur));
        if out.len() == lines - 1 {
            cur = words[i..].join(" ");
            break;
        }
        cur = w.to_string();
    }
    if !cur.is_empty() {
        out.push(cur);
    }
    out.truncate(lines);
    for l in &mut out {
        *l = fit(l, font, size, max);
    }
    out
}

/// Text for a literal PDF string in WinAnsiEncoding.
fn pdf_string(s: &str) -> Vec<u8> {
    let mut out = Vec::with_capacity(s.len() + 2);
    out.push(b'(');
    for ch in s.chars() {
        let b = match ch {
            '(' | ')' | '\\' => {
                out.push(b'\\');
                ch as u8
            }
            ' '..='~' => ch as u8,
            '\u{a0}'..='\u{ff}' => ch as u32 as u8,
            '€' => 0x80,
            '…' => 0x85,
            '‘' => 0x91,
            '’' => 0x92,
            '“' => 0x93,
            '”' => 0x94,
            '•' => 0x95,
            '–' => 0x96,
            '—' => 0x97,
            '™' => 0x99,
            _ => b'?',
        };
        out.push(b);
    }
    out.push(b')');
    out
}

/// One page's drawing commands, in points with y measured down from the top of the page.
#[derive(Default)]
struct Content(Vec<u8>);

impl Content {
    fn op(&mut self, s: &str) {
        self.0.extend_from_slice(s.as_bytes());
        self.0.push(b'\n');
    }
    fn text(&mut self, x: f32, y: f32, font: Font, size: f32, rgb: [f32; 3], s: &str) {
        let f = match font {
            Font::Regular => "F1",
            Font::Bold => "F2",
        };
        self.op(&format!("BT /{f} {size:.2} Tf {:.3} {:.3} {:.3} rg {x:.2} {:.2} Td", rgb[0], rgb[1], rgb[2], PAGE_H - y));
        self.0.extend_from_slice(&pdf_string(s));
        self.op(" Tj ET");
    }
    fn rect_stroke(&mut self, x: f32, y: f32, w: f32, h: f32, rgb: [f32; 3], line: f32) {
        self.op(&format!("{:.3} {:.3} {:.3} RG {line:.2} w {x:.2} {:.2} {w:.2} {h:.2} re S", rgb[0], rgb[1], rgb[2], PAGE_H - y - h));
    }
    fn rect_fill(&mut self, x: f32, y: f32, w: f32, h: f32, rgb: [f32; 3]) {
        self.op(&format!("{:.3} {:.3} {:.3} rg {x:.2} {:.2} {w:.2} {h:.2} re f", rgb[0], rgb[1], rgb[2], PAGE_H - y - h));
    }
    fn line(&mut self, x0: f32, y0: f32, x1: f32, y1: f32, rgb: [f32; 3], line: f32) {
        self.op(&format!(
            "{:.3} {:.3} {:.3} RG {line:.2} w {x0:.2} {:.2} m {x1:.2} {:.2} l S",
            rgb[0],
            rgb[1],
            rgb[2],
            PAGE_H - y0,
            PAGE_H - y1
        ));
    }
    fn image(&mut self, index: usize, x: f32, y: f32, w: f32, h: f32) {
        self.op(&format!("q {w:.2} 0 0 {h:.2} {x:.2} {:.2} cm /Im{index} Do Q", PAGE_H - y - h));
    }
}

/// A minimal PDF writer: two standard fonts, RGB images and pages.
struct Pdf {
    /// Object bodies; object n is `objects[n - 1]`.
    objects: Vec<Vec<u8>>,
    images: Vec<usize>,
    pages: Vec<usize>,
}

const CATALOG: usize = 1;
const PAGES: usize = 2;
const FONT_REGULAR: usize = 3;
const FONT_BOLD: usize = 4;

impl Pdf {
    fn new() -> Pdf {
        let font = |name: &str| format!("<< /Type /Font /Subtype /Type1 /BaseFont /{name} /Encoding /WinAnsiEncoding >>").into_bytes();
        Pdf {
            objects: vec![Vec::new(), Vec::new(), font("Helvetica"), font("Helvetica-Bold")],
            images: Vec::new(),
            pages: Vec::new(),
        }
    }
    fn add(&mut self, body: Vec<u8>) -> usize {
        self.objects.push(body);
        self.objects.len()
    }
    fn stream(dict: &str, data: &[u8]) -> Vec<u8> {
        let z = compress_to_vec_zlib(data, 6);
        let mut b = format!("<< {dict} /Filter /FlateDecode /Length {} >>\nstream\n", z.len()).into_bytes();
        b.extend_from_slice(&z);
        b.extend_from_slice(b"\nendstream");
        b
    }
    /// Add an RGB image; returns its index for [`Content::image`].
    fn image(&mut self, w: u32, h: u32, rgb: &[u8]) -> usize {
        let dict = format!("/Type /XObject /Subtype /Image /Width {w} /Height {h} /ColorSpace /DeviceRGB /BitsPerComponent 8");
        let obj = self.add(Self::stream(&dict, rgb));
        self.images.push(obj);
        self.images.len() - 1
    }
    fn page(&mut self, content: Vec<u8>) {
        let c = self.add(Self::stream("", &content));
        let mut xobjects = String::new();
        for (i, o) in self.images.iter().enumerate() {
            let _ = write!(xobjects, "/Im{i} {o} 0 R ");
        }
        let page = format!(
            "<< /Type /Page /Parent {PAGES} 0 R /MediaBox [0 0 {PAGE_W} {PAGE_H}] /Contents {c} 0 R \
             /Resources << /Font << /F1 {FONT_REGULAR} 0 R /F2 {FONT_BOLD} 0 R >> /XObject << {xobjects}>> >> >>"
        );
        let p = self.add(page.into_bytes());
        self.pages.push(p);
    }
    fn finish(mut self, title: &str) -> Vec<u8> {
        self.objects[CATALOG - 1] = format!("<< /Type /Catalog /Pages {PAGES} 0 R >>").into_bytes();
        let kids: Vec<String> = self.pages.iter().map(|p| format!("{p} 0 R")).collect();
        self.objects[PAGES - 1] = format!("<< /Type /Pages /Kids [{}] /Count {} >>", kids.join(" "), self.pages.len()).into_bytes();
        let mut info = b"<< /Producer (SuperBrick) /Title ".to_vec();
        info.extend_from_slice(&pdf_string(&format!("{title} - parts list")));
        info.extend_from_slice(b" >>");
        let info = self.add(info);
        let mut out = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n".to_vec();
        let mut offsets = Vec::with_capacity(self.objects.len());
        for (i, body) in self.objects.iter().enumerate() {
            offsets.push(out.len());
            out.extend_from_slice(format!("{} 0 obj\n", i + 1).as_bytes());
            out.extend_from_slice(body);
            out.extend_from_slice(b"\nendobj\n");
        }
        let xref = out.len();
        out.extend_from_slice(format!("xref\n0 {}\n0000000000 65535 f \n", self.objects.len() + 1).as_bytes());
        for o in offsets {
            out.extend_from_slice(format!("{o:010} 00000 n \n").as_bytes());
        }
        out.extend_from_slice(
            format!(
                "trailer\n<< /Size {} /Root {CATALOG} 0 R /Info {info} 0 R >>\nstartxref\n{xref}\n%%EOF\n",
                self.objects.len() + 1
            )
            .as_bytes(),
        );
        out
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn long_names_wrap_to_two_lines_and_end_in_an_ellipsis() {
        let lines = wrap("Technic Beam 1 x 2 Thin with Pin Hole and Axle Hole and a very long description indeed", Font::Regular, 7.5, 80.0, 2);
        assert_eq!(lines.len(), 2);
        assert!(lines[1].ends_with('…'));
        assert!(lines.iter().all(|l| width(l, Font::Regular, 7.5) <= 80.0));
    }

    #[test]
    fn pdf_strings_escape_brackets_and_map_symbols() {
        assert_eq!(pdf_string("Plate 1 × 2 (a\\b)"), b"(Plate 1 \xd7 2 \\(a\\\\b\\))".to_vec());
        assert_eq!(pdf_string("日"), b"(?)".to_vec());
    }

    #[test]
    fn the_writer_makes_a_well_formed_file() {
        let mut d = Pdf::new();
        let im = d.image(1, 1, &[255, 0, 0]);
        let mut c = Content::default();
        c.image(im, 10.0, 10.0, 20.0, 20.0);
        c.text(10.0, 50.0, Font::Bold, 11.0, INK, "3×");
        d.page(c.0);
        let bytes = d.finish("Test");
        assert!(bytes.starts_with(b"%PDF-1.4"));
        let find = |hay: &[u8], needle: &[u8]| hay.windows(needle.len()).rposition(|w| w == needle);
        assert!(find(&bytes, b"/Count 1").is_some());
        // Every xref offset points at the start of its object.
        let sx = find(&bytes, b"startxref\n").unwrap() + 10;
        let xref: usize = String::from_utf8_lossy(&bytes[sx..]).lines().next().unwrap().parse().unwrap();
        let table = String::from_utf8_lossy(&bytes[xref..sx]).to_string();
        let mut n = 0;
        for line in table.lines().skip(3).take_while(|l| l.ends_with(" n ")) {
            n += 1;
            let at: usize = line[..10].parse().unwrap();
            assert!(bytes[at..].starts_with(format!("{n} 0 obj").as_bytes()), "object {n}");
        }
        assert_eq!(n, 8); // catalog, pages, two fonts, image, content, page, info
    }
}
