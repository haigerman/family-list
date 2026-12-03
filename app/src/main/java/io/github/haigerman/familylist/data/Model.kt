package io.github.haigerman.familylist.data

import java.time.LocalDateTime

/** Die Dateien im OpenCloud-Space. */
enum class Doc(val file: String) {
    SHOP("Einkaufsliste.md"),
    TASKS("Tasks.md"),
    FAMILY("Familie.md"),
    BIRTHDAYS("Geburtstage.md"),
    NOTES("Notizen.md"),
}

/** Ordner im Space, in dem die Anhänge der Notizen liegen – je Notiz ein Unterordner. */
const val ATTACHMENT_FOLDER = "Anhänge"

/**
 * Sprechender Ordnername für die Anhänge einer Notiz: „2026-12-03 Pro und Kontra Nintendo Switch“.
 * Wie folder_name im Wrapper: Buchstaben, Ziffern, Leerzeichen, Punkt, Minus, Unterstrich.
 */
fun attachmentFolderName(title: String, created: java.time.LocalDateTime): String {
    val base = title.replace(Regex("[^\\p{L}\\p{M}\\p{N}_ .\\-]+"), " ").replace(Regex("\\s+"), " ")
        .trim(' ', '.', '-', '_').take(60).trimEnd(' ', '.', '-', '_').ifEmpty { "Notiz" }
    return created.format(java.time.format.DateTimeFormatter.ISO_LOCAL_DATE) + " " + base
}

/** Pfad für den Markdown-Link: Leerzeichen und Klammern kodiert, sonst bliebe der Link nicht ganz. */
fun linkPath(path: String): String =
    path.replace("%", "%25").replace(" ", "%20").replace("(", "%28").replace(")", "%29")

/** Die Anhang-Ordner einer Notiz („Anhänge/2026-12-03 Einkauf“), aus den Pfaden ihrer Anhänge. */
fun Note.attachmentFolders(): Set<String> =
    attachments.map { io.github.haigerman.familylist.cloud.OpenCloudClient.splitPath(it.path) }
        .filter { it.size == 3 && it[0] == ATTACHMENT_FOLDER }.map { it.take(2).joinToString("/") }.toSet()

data class ShopItem(
    val id: String,
    val text: String,
    val done: Boolean = false,
    /** Name dessen, der den Eintrag geschrieben hat. */
    val by: String = "",
)

data class Task(
    val id: String,
    val title: String,
    val done: Boolean = false,
    /** Namen der Familienmitglieder, denen der Task zugeordnet ist. Leer: geht alle an. */
    val assignees: List<String> = emptyList(),
    /** Erinnerungszeit (Ortszeit) oder null. */
    val due: LocalDateTime? = null,
    val note: String = "",
    val by: String = "",
)

data class Birthday(
    val id: String,
    val name: String,
    val month: Int,
    val day: Int,
    /** Geburtsjahr, wenn bekannt – dann zeigt die App, wie alt jemand wird. */
    val year: Int? = null,
    val by: String = "",
)

/** Eine Datei, die an einer Notiz hängt. [path] ist relativ zum Space, z. B. „Anhänge/k3f9x2ab/Liste.pdf“. */
data class Attachment(val name: String, val path: String) {
    val isImage: Boolean get() = name.substringAfterLast('.', "").lowercase() in setOf("jpg", "jpeg", "png", "webp", "gif", "heic")
    val isPdf: Boolean get() = name.lowercase().endsWith(".pdf")
}

/**
 * Eine Notiz. Die App zeigt sie nur der Person, die sie angelegt hat ([by]) – im Space können
 * alle sie lesen. Notizen ohne Namen (von Hand in OpenCloud geschrieben) sehen alle.
 */
data class Note(
    val id: String,
    val title: String,
    val text: String = "",
    val by: String = "",
    val created: LocalDateTime? = null,
    val attachments: List<Attachment> = emptyList(),
) {
    fun visibleFor(name: String): Boolean = by.isBlank() || (name.isNotBlank() && by.equals(name, ignoreCase = true))
}

data class Member(
    val id: String,
    val name: String,
    /** Farbe des Tags als 0xRRGGBB. */
    val color: Int,
)

data class FamilyData(
    val shop: List<ShopItem> = emptyList(),
    val tasks: List<Task> = emptyList(),
    val members: List<Member> = emptyList(),
    val birthdays: List<Birthday> = emptyList(),
    val notes: List<Note> = emptyList(),
) {
    fun colorOf(name: String): Int =
        members.firstOrNull { it.name.equals(name, ignoreCase = true) }?.color ?: fallbackColor(name)
}

/** Die Farben, die für den eigenen Tag zur Wahl stehen. */
val TAG_COLORS = listOf(
    0xE8C77A, 0xFF8A65, 0x7FD1AE, 0x82B1FF, 0xB39DDB, 0xF48FB1,
    0x4DD0E1, 0xC5E1A5, 0xFFB74D, 0xEF5350, 0xF2C94C, 0xB0BEC5,
)

/** Farbe für Namen, die (noch) nicht in der Familienliste stehen: immer dieselbe je Name. */
fun fallbackColor(name: String): Int =
    TAG_COLORS[Math.floorMod(name.trim().lowercase().hashCode(), TAG_COLORS.size)]

/** Macht aus einer Eingabe einen Namen, der sich als Tag schreiben lässt. */
fun cleanName(input: String): String =
    input.replace(Regex("[<>@_()\\[\\]\\p{Cntrl}]"), " ").replace(Regex("\\s+"), " ").trim().take(30)

fun newId(): String {
    val chars = "abcdefghijklmnopqrstuvwxyz0123456789"
    val random = java.security.SecureRandom()
    return String(CharArray(8) { chars[random.nextInt(chars.length)] })
}
