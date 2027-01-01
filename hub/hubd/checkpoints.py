"""Checkpoints: states of a song's edit to go back to (user, 2026-12-31).

They work like named versions in Google Docs: one straight timeline, no branches. A
checkpoint is a copy of the whole edit (the audio and where it sits, the cut, start and end,
look, title, story, …) that never changes. One is made:

- by hand, with a name or without (the page then shows its time);
- by every "Make video" and "Make story", and the render is made from it, so the edit can go
  on changing while renders wait their turn;
- of what's there now, before going back to an older one, before a smart cut replaces the
  cut, before new audio replaces the audio, and when another window saves over it. Not if a
  checkpoint already holds that state.

Going back copies the checkpoint into the song's edit, which makes it the newest version.
The files: checkpoint_files.py.
"""
import os
import threading
import time

import checkpoint_files as files
from editor_projects import ProjectError

NAME_MAX = 80
FROM_THE_PAGE = ("manual", "before_smart_cut")


def clean_name(name):
    """The name on one line and not too long; None when there is nothing left of it."""
    if name is None:
        return None
    if not isinstance(name, str):
        raise ProjectError("a checkpoint's name must be text")
    return " ".join(name.split())[:NAME_MAX] or None


class Checkpoints:
    """The checkpoints of every edit.

    editor: editor_projects.EditorProjects, whose working copies these are states of.
    """

    def __init__(self, root, editor, clock=time.time):
        self.root = root
        self.editor = editor
        self.clock = clock
        self.lock = threading.RLock()
        self.read_already = {}          # path -> ((mtime, size), summary, fingerprint): the archive asks every 3 s

    # -- reading
    def folder(self, take_id, song_id):
        """The folder with this song's checkpoints; refuses bad ids."""
        self.editor._check_ids(take_id, song_id, 1)
        return files.folder_of(self.root, take_id, song_id)

    def path(self, take_id, song_id, checkpoint_id):
        """The checkpoint's file; refuses bad ids."""
        if not files.ID.match(str(checkpoint_id or "")):
            raise ProjectError("bad checkpoint")
        return os.path.join(self.folder(take_id, song_id), checkpoint_id + ".json")

    def get(self, take_id, song_id, checkpoint_id):
        """The whole checkpoint, its edit included; refuses one that is gone."""
        document = files.read(self.path(take_id, song_id, checkpoint_id))
        if document is None:
            raise ProjectError("that checkpoint isn't there any more")
        return document

    def _described(self, take_id, song_id):
        """[(summary, fingerprint)] of the song's checkpoints, newest first."""
        folder = self.folder(take_id, song_id)
        out = []
        for checkpoint_id in files.names_in(folder):
            path = os.path.join(folder, checkpoint_id + ".json")
            try:
                info = os.stat(path)
            except OSError:
                continue
            stamp = (info.st_mtime_ns, info.st_size)
            known = self.read_already.get(path)
            if not known or known[0] != stamp:
                document = files.read(path)
                if document is None:
                    continue
                known = self.read_already[path] = (stamp, summary(document),
                                                   files.fingerprint(document["edit"], document.get("bounce_start_ns")))
            out.append(known[1:])
        return sorted(out, key=lambda found: (found[0]["at"], found[0]["id"]), reverse=True)

    def list(self, take_id, song_id):
        """The song's checkpoints without their edits, newest first."""
        return [dict(found) for found, _ in self._described(take_id, song_id)]

    # -- making them
    def _working_copy(self, take_id, song_id):
        """(the song's edit as saved now, where its audio sits), or (None, None) before there is one."""
        edit = self.editor._newest_working_copy(take_id, song_id)
        if not isinstance(edit, dict) or not edit.get("cuts"):
            return None, None
        edit = dict(edit, song_version=self.editor.audio_version(take_id, song_id, edit))
        try:
            return edit, self.editor.audio_position(take_id, song_id, edit["song_version"], edit)["start_ns"]
        except (OSError, ValueError, KeyError):  # the drive with the take isn't in
            return edit, None

    def _add(self, take_id, song_id, kind, edit, bounce_start_ns, name=None):
        folder, at = self.folder(take_id, song_id), self.clock()
        document = files.document(files.free_id(folder, at), at, kind, edit, edit["song_version"],
                                  bounce_start_ns, name)
        files.write(folder, document)
        return summary(document)

    def make(self, take_id, song_id, kind="manual", name=None):
        """A checkpoint of the song's edit as saved now.

        If the newest one already holds exactly this state, that one is used (and takes the name, if
        it has none).
        """
        if kind not in files.KINDS:
            raise ProjectError("bad kind of checkpoint")
        name = clean_name(name)
        with self.lock:
            edit, start_ns = self._working_copy(take_id, song_id)
            if edit is None:
                raise ProjectError("nothing to save yet: make a cut in the editor first")
            newest = next(iter(self._described(take_id, song_id)), None)
            if (newest and newest[1] == files.fingerprint(edit, start_ns)
                    and (not name or newest[0]["name"] in (None, name))):
                return self.rename(take_id, song_id, newest[0]["id"], name) if name else dict(newest[0])
            return self._add(take_id, song_id, kind, edit, start_ns, name)

    def keep_current(self, take_id, song_id, kind):
        """Before the edit is replaced: a checkpoint of it, unless one already holds this state.

        Returns the new checkpoint, or None when nothing would be lost.
        """
        with self.lock:
            edit, start_ns = self._working_copy(take_id, song_id)
            if edit is None:
                return None
            mark = files.fingerprint(edit, start_ns)
            if any(found == mark for _, found in self._described(take_id, song_id)):
                return None
            return self._add(take_id, song_id, kind, edit, start_ns)

    def new_audio(self, take_id, song_id, version):
        """An uploaded file becomes the edit's audio (user, 2026-12-31).

        Without an edit there's nothing to do: a song starts with its newest audio.
        """
        with self.lock:
            edit = self.editor._newest_working_copy(take_id, song_id)
            if not isinstance(edit, dict) or ("bounce_start_ns" in edit and edit.get("song_version") == version):
                return None
            if "bounce_start_ns" not in edit:    # from before the audio was part of it: it used the newest till now
                edit = dict(edit, bounce_start_ns=None,
                            song_version=self.editor.audio_version(take_id, song_id, edit, before=version))
                self.editor._write_working_copy(take_id, song_id, edit)
            return self._replace_audio(take_id, song_id, edit, version)

    def use_latest_audio(self, take_id, song_id):
        """Put the newest upload in the edit: the editor's "Update with latest audio".

        The editor's "Update with latest audio" (user, 2026-12-31): an edit gone back to an older
        video gets the newest upload. It goes where the user last put that file by hand, if they
        did, so it's aligned only once; else where the hub puts it.
        """
        with self.lock:
            edit = self.editor._newest_working_copy(take_id, song_id)
            latest = self.editor.audio_version(take_id, song_id, None)
            if not isinstance(edit, dict) or self.editor.audio_version(take_id, song_id, edit) == latest:
                raise ProjectError("this edit has the latest audio already")
            by_hand = next((found for found, _ in self._described(take_id, song_id)
                            if found["bounce_version"] == latest and found["aligned_by_hand"]
                            and found["bounce_start_ns"] is not None), None)
            return self._replace_audio(take_id, song_id, edit, latest, by_hand and by_hand["bounce_start_ns"])

    def _replace_audio(self, take_id, song_id, edit, version, by_hand_ns=None):
        """Another file for the edit; everything else in it stays.

        What was there first becomes a checkpoint, with the audio it had. by_hand_ns: where the user
        put this file, or None.
        """
        _, start_ns = self._working_copy(take_id, song_id)
        kept = self.keep_current(take_id, song_id, "before_new_audio")
        self.editor._write_working_copy(take_id, song_id, dict(
            edit, song_version=version, bounce_start_ns=by_hand_ns, aligned_by_hand=by_hand_ns is not None,
            bounce_start_was_ns=start_ns, before_audio_saved_at=edit.get("saved_at"), saved_at=self.clock()))
        return kept

    def rename(self, take_id, song_id, checkpoint_id, name):
        """Name it, or with an empty name go back to showing its time."""
        with self.lock:
            document = self.get(take_id, song_id, checkpoint_id)
            document["name"] = clean_name(name)
            files.write(self.folder(take_id, song_id), document)
            return summary(document)

    # -- going back
    def restore(self, take_id, song_id, checkpoint_id):
        """Make a checkpoint the song's edit again, its audio and where that sat included.

        What was there first becomes a checkpoint of its own.
        """
        with self.lock:
            document = self.get(take_id, song_id, checkpoint_id)
            kept = self.keep_current(take_id, song_id, "before_restore")
            edit = dict(document["edit"], song_version=document["bounce_version"],
                        bounce_start_ns=document.get("bounce_start_ns"), saved_at=self.clock())
            for key in ("checkpoint", "asked", "rendered_at"):    # from a finished video's copy of its edit
                edit.pop(key, None)
            self.editor._write_working_copy(take_id, song_id, edit)
            return {"version": document["bounce_version"], "saved_at": edit["saved_at"], "kept": kept,
                    "checkpoint": summary(document)}

    def save_edit(self, take_id, song_id, version, edit):
        """The editor's save.

        based_on: the saved_at of the edit the page started from. If another window has saved since,
        that state is kept as a checkpoint first.
        """
        with self.lock:
            if "based_on" in edit:
                current = self.editor._newest_working_copy(take_id, song_id)
                # Only the audio was replaced since (new_audio)? The new one stays, so nothing is lost.
                known = [current[key] for key in ("saved_at", "before_audio_saved_at")
                         if key in current] if isinstance(current, dict) else None
                if known is not None and edit["based_on"] not in (known or [None]):
                    self.keep_current(take_id, song_id, "before_other_window")
            return self.editor.save_edit(take_id, song_id, version, edit)


def summary(document):
    """What the lists show: everything but the edit, plus where it starts and ends."""
    edit = document["edit"]
    range_ns = edit.get("range_ns") or [0, 0]
    story_ns = files.shown_ns(edit, story=True)
    shown_ns = story_ns if document["kind"] == "story" else files.shown_ns(edit)
    camera = None
    for cut in edit.get("cuts") or []:
        if camera is None or cut["at_ns"] <= shown_ns[0]:
            camera = cut["camera"]
    return {"id": document["id"], "at": document["at"], "kind": document["kind"], "name": document.get("name"),
            "bounce_version": document["bounce_version"], "bounce_start_ns": document.get("bounce_start_ns"),
            "aligned_by_hand": bool(edit.get("aligned_by_hand")),
            "start_s": round(shown_ns[0] / 1e9, 3), "end_s": round(shown_ns[1] / 1e9, 3),
            # a story can be made from a checkpoint that was there already, of another kind
            "story_s": [round(at / 1e9, 3) for at in story_ns],
            "cuts": len(edit.get("cuts") or []),
            # The picture beside it in the editor: this camera at this moment on the hub clock.
            "picture": {"camera": camera, "at_ns": range_ns[0] + shown_ns[0]}}
