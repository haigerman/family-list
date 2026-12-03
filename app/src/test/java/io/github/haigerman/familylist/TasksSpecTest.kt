package io.github.haigerman.familylist

import io.github.haigerman.familylist.data.Markdown
import io.github.haigerman.familylist.data.Task
import org.junit.Assert.assertEquals
import org.junit.Test
import java.io.File
import java.time.LocalDateTime

/** Dieselbe Datei prüft der Wrapper (wrapper/tests/test_tasks.py) – Tasks aus dem Chat liest die App genauso. */
class TasksSpecTest {
    private val sample = File("../spec/tasks-beispiel.md").readText()

    private val expected = listOf(
        Task("t1a2b3c4", "Müll rausbringen", false, listOf("David", "Anna Maria"), LocalDateTime.of(2026, 12, 5, 18, 0), "Gelbe Tonne\nnicht vergessen", "David"),
        Task("t5d6e7f8", "Oma anrufen", true, emptyList(), null, "", "Anna Maria"),
        Task("t9g0h1i2", "Zahnarzt Termin machen", false, listOf("Mia"), LocalDateTime.of(2027, 1, 3, 7, 5), "", ""),
    )

    @Test fun readsTheSharedSample() = assertEquals(expected, Markdown.parseTasks(sample))

    @Test fun writesTheSharedSampleExactly() = assertEquals(sample, Markdown.writeTasks(expected))

    @Test fun handWrittenIdsMatchTheWrapper() =
        assertEquals(listOf("x3ac870e6", "x3ac870e6-2"), Markdown.parseTasks("- [ ] Auto waschen\n- Auto waschen").map { it.id })
}
