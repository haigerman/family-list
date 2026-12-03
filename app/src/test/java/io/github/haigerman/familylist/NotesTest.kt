package io.github.haigerman.familylist

import io.github.haigerman.familylist.cloud.OpenCloudClient
import io.github.haigerman.familylist.data.Attachment
import io.github.haigerman.familylist.data.FamilyData
import io.github.haigerman.familylist.data.Markdown
import io.github.haigerman.familylist.data.Note
import io.github.haigerman.familylist.data.NoteDelete
import io.github.haigerman.familylist.data.NotePut
import io.github.haigerman.familylist.data.NoteRetag
import io.github.haigerman.familylist.data.OpCodec
import io.github.haigerman.familylist.data.apply
import io.github.haigerman.familylist.data.attachmentFolderName
import io.github.haigerman.familylist.data.attachmentFolders
import io.github.haigerman.familylist.data.linkPath
import io.github.haigerman.familylist.ui.myNotes
import io.github.haigerman.familylist.ui.plainPreview
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.time.LocalDateTime

class NotesTest {
    /** Dieselbe Datei prüft auch der Wrapper (wrapper/tests) – so passen beide Seiten zusammen. */
    private val sample = File("../spec/notizen-beispiel.md").readText()

    private val expected = listOf(
        Note(
            "k3f9x2ab", "Pro und Kontra Nintendo Switch",
            "Gesammelt im Chat mit Claude.\n\n- Pro: gemeinsam spielen\n- Kontra: **Bildschirmzeit**\n## Keine Überschrift, sondern Text\n📎 auch kein Anhang",
            "Anna Maria", LocalDateTime.of(2026, 12, 1, 10, 15),
            listOf(
                Attachment("Pro-Kontra-Switch.pdf", "Anhänge/k3f9x2ab/Pro-Kontra-Switch.pdf"),
                Attachment("Foto vom Laden.jpg", "Anhänge/k3f9x2ab/Foto-vom-Laden.jpg"),
            ),
        ),
        Note("p0q1r2s3", "Baumarkt", "Schrauben 4x40", "David", LocalDateTime.of(2026, 11, 30, 18, 2)),
        Note("t1t2t3t4", "Nur ein Titel", "", "David", LocalDateTime.of(2026, 11, 29, 7, 0)),
        Note(
            "w5w6w7w8", "Einkauf Baumarkt", "Liste im Anhang", "David", LocalDateTime.of(2026, 12, 3, 9, 5),
            listOf(Attachment("Liste.pdf", "Anhänge/2026-12-03%20Einkauf%20Baumarkt/Liste.pdf")),
        ),
    )

    @Test fun readsTheSharedSample() = assertEquals(expected, Markdown.parseNotes(sample))

    @Test fun writesTheSharedSampleExactly() = assertEquals(sample, Markdown.writeNotes(expected))

    @Test fun handWrittenNotes() {
        val notes = Markdown.parseNotes("# Notizen\nEinleitung wird ignoriert\n## Idee\nText\n## Idee\n\n📎 [Bild](Anh%C3%A4nge/x/Bild%201.jpg)\n")
        assertEquals(listOf("Idee", "Idee"), notes.map { it.title })
        assertTrue(notes[0].id != notes[1].id)
        assertEquals("", notes[0].by)
        assertEquals(listOf("Anhänge", "x", "Bild 1.jpg"), OpenCloudClient.splitPath(notes[1].attachments[0].path))
        // ohne Namen: alle sehen sie
        assertEquals(2, myNotes(FamilyData(notes = notes), "David").size)
    }

    @Test fun onlyTheAuthorSeesANote() {
        val data = FamilyData(notes = expected)
        assertEquals(listOf("w5w6w7w8", "p0q1r2s3", "t1t2t3t4"), myNotes(data, "david").map { it.id })
        assertEquals(listOf("k3f9x2ab"), myNotes(data, "Anna Maria").map { it.id })
        assertEquals(emptyList<Note>(), myNotes(data, "Mia"))
        assertEquals(emptyList<Note>(), myNotes(data, ""))
    }

    @Test fun opsKeepAuthorAndDate() {
        val ops = listOf(
            NotePut(expected[1].copy(title = "Baumarkt Samstag", by = "Mia", created = null)),
            NotePut(Note("neu", "Neu", "x", "David", LocalDateTime.of(2026, 12, 1, 12, 0), listOf(Attachment("a.pdf", "Anhänge/neu/a.pdf")))),
            NoteDelete(listOf("t1t2t3t4")),
            NoteRetag("Anna Maria", "Anna"),
        )
        assertEquals(ops, OpCodec.decode(OpCodec.encode(ops)))
        val result = FamilyData(notes = expected).apply(ops).notes
        assertEquals(listOf("k3f9x2ab", "p0q1r2s3", "w5w6w7w8", "neu"), result.map { it.id })
        assertEquals("Anna", result[0].by)
        assertEquals(expected[1].copy(title = "Baumarkt Samstag"), result[1])
    }

    @Test fun pathsCannotLeaveTheSpace() {
        assertEquals(listOf("Anhänge", "x", "a.pdf"), OpenCloudClient.splitPath("/Anhänge/../x/./a.pdf").let { listOf(it[0]) + it.drop(1) })
        assertEquals(listOf("etc", "passwd"), OpenCloudClient.splitPath("../../etc/passwd"))
    }

    /** Dieselben Fälle wie test_speaking_folder_names im Wrapper. */
    @Test fun speakingFolderNames() {
        val at = LocalDateTime.of(2026, 12, 3, 9, 5)
        assertEquals("2026-12-03 Pro Kontra Nintendo Switch", attachmentFolderName("Pro & Kontra: Nintendo Switch?", at))
        assertEquals("2026-12-03 Notiz", attachmentFolderName("  ../..  ", at))
        assertEquals("2026-12-03 Übersicht Größen für Möbel", attachmentFolderName("Übersicht Größen für Möbel", at))
        assertEquals(11 + 60, attachmentFolderName("x".repeat(200), at).length)
        val path = "Anhänge/2026-12-03 Einkauf (2)/Liste.pdf"
        assertEquals("Anhänge/2026-12-03%20Einkauf%20%282%29/Liste.pdf", linkPath(path))
        assertEquals(listOf("Anhänge", "2026-12-03 Einkauf (2)", "Liste.pdf"), OpenCloudClient.splitPath(linkPath(path)))
        assertEquals(setOf("Anhänge/2026-12-03 Einkauf Baumarkt"), expected[3].attachmentFolders())
        assertEquals(setOf("Anhänge/k3f9x2ab"), expected[0].attachmentFolders())
    }

    @Test fun previewWithoutMarkdown() {
        assertEquals("Titel\n• Punkt fett\n• erledigt\nLink", plainPreview("# Titel\n- Punkt **fett**\n- [x] erledigt\n\n---\n[Link](https://x)"))
    }
}
