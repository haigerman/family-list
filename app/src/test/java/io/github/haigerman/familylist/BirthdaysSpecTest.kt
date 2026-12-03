package io.github.haigerman.familylist

import io.github.haigerman.familylist.data.Birthday
import io.github.haigerman.familylist.data.Markdown
import org.junit.Assert.assertEquals
import org.junit.Test
import java.io.File

/** Dieselbe Datei prüft der Wrapper (wrapper/tests/test_birthdays.py) – Geburtstage aus dem Chat liest die App genauso. */
class BirthdaysSpecTest {
    private val sample = File("../spec/geburtstage-beispiel.md").readText()

    private val expected = listOf(
        Birthday("b1c2d3e4", "Lea", 2, 29, 2004, ""),
        Birthday("b5f6g7h8", "Oma Erna", 3, 14, 1948, "Anna Maria"),
        Birthday("b9i0j1k2", "Mia", 11, 23, null, "David"),
    )

    @Test fun readsTheSharedSample() = assertEquals(expected, Markdown.parseBirthdays(sample))

    @Test fun writesTheSharedSampleSortedByCalendar() = assertEquals(sample, Markdown.writeBirthdays(expected.reversed()))
}
