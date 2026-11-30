//! Undo a subbuild: put one copy's pieces back into the model it sits in, loose, exactly
//! where the copy shows them.

use crate::{Engine, Id, Part, Result};
use ldraw::{model::{Line, PartLine}, Color};

impl Engine {
    /// Replace the subbuild instance `id` with the pieces it shows, in its place in its file
    /// (same step), turned and moved as the instance places them and in its colour where a
    /// piece takes the main colour. Nested subbuilds come out as instances of their own.
    ///
    /// When this is the subbuild's last copy its pieces move out and keep their ids, leaving the
    /// subbuild empty; otherwise they are new pieces and the other copies stay as they are.
    /// Nothing moves on screen, so there is nothing to check. Returns the pieces placed.
    pub(crate) fn dissolve_subbuild(&mut self, id: Id) -> Result<Vec<Id>> {
        let instance = self.model.parts.get(&id).ok_or_else(|| format!("unknown part #{id}"))?.clone();
        let sub = self
            .model
            .doc
            .file_index(&instance.name)
            .filter(|&f| f != instance.file)
            .ok_or_else(|| format!("#{id} is a piece, not a subbuild"))?;
        let mut kids: Vec<Part> = self.model.parts.values().filter(|p| p.file == sub).cloned().collect();
        if kids.is_empty() {
            return Err(format!("{} is empty", instance.name));
        }
        kids.sort_by_key(|p| p.line);
        let last = !self
            .model
            .parts
            .values()
            .any(|p| p.id != id && p.name.eq_ignore_ascii_case(&instance.name) && p.file != sub);
        let (file, eol) = (instance.file, self.model.doc.eol);
        self.model.parts.remove(&id);
        self.model.selection.remove(&id);
        self.model.doc.files[file].lines[instance.line] =
            Line::new(&format!("0 // subbuild {} taken apart", instance.name), eol);
        let mut placed = Vec::with_capacity(kids.len());
        for (k, kid) in kids.into_iter().enumerate() {
            let new_id = if last {
                self.model.parts.remove(&kid.id);
                self.model.doc.files[sub].lines[kid.line] = Line::new("0 // moved out", eol);
                kid.id
            } else {
                self.allocate()
            };
            let part = Part {
                id: new_id,
                file,
                line: instance.line + 1 + k,
                revision: kid.revision,
                color: if kid.color == Color::MAIN.0 { instance.color } else { kid.color },
                pos: instance.rot * kid.pos + instance.pos,
                rot: instance.rot * kid.rot,
                step: instance.step,
                hidden: kid.hidden || instance.hidden,
                locked: kid.locked || instance.locked,
                name: kid.name,
            };
            let text = PartLine { name: part.name.clone(), color: Color(part.color), pos: part.pos, rot: part.rot };
            self.model.insert_line(file, part.line, Line::part(text, eol));
            self.model.parts.insert(new_id, part);
            placed.push(new_id);
        }
        self.model.restep(file);
        self.model.selection = placed.iter().copied().collect();
        Ok(placed)
    }
}
