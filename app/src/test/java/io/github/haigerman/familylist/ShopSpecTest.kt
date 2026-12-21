package io.github.haigerman.familylist

import io.github.haigerman.familylist.data.Markdown
import io.github.haigerman.familylist.data.ShopItem
import org.junit.Assert.assertEquals
import org.junit.Test
import java.io.File

/** Dieselbe Datei prüft der Wrapper (wrapper/tests/test_shop.py) – Einträge aus dem Chat liest die App genauso. */
class ShopSpecTest {
    private val sample = File("../spec/einkaufsliste-beispiel.md").readText()

    private val expected = listOf(
        ShopItem("s1a2b3c4", "2 l Milch", false, "Anna Maria"),
        ShopItem("s5d6e7f8", "Eier (10 Stück)", true, "David"),
        ShopItem("s9g0h1i2", "Brot", false, ""),
    )

    @Test fun readsTheSharedSample() = assertEquals(expected, Markdown.parseShop(sample))

    @Test fun writesTheSharedSampleExactly() = assertEquals(sample, Markdown.writeShop(expected))

    @Test fun handWrittenIdsMatchTheWrapper() =
        assertEquals(listOf("x3ac870e6", "x3ac870e6-2"), Markdown.parseShop("- [ ] Auto waschen\n- Auto waschen").map { it.id })
}
