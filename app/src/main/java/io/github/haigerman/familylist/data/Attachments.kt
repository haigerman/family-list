package io.github.haigerman.familylist.data

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.ImageDecoder
import android.net.Uri
import android.os.Build
import android.provider.OpenableColumns
import android.webkit.MimeTypeMap
import androidx.core.content.FileProvider
import io.github.haigerman.familylist.cloud.OpenCloudClient
import io.github.haigerman.familylist.cloud.OpenCloudException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File

/**
 * Anhänge der Notizen: hochladen (aus der Dateiauswahl), auf dem Gerät zwischenspeichern und mit
 * einer passenden App öffnen. Die Dateien liegen im Space unter „Anhänge/<Notiz>/<Datei>“.
 */
object Attachments {
    /** Größte Datei, die die App hochlädt. */
    const val MAX_BYTES = 25L * 1024 * 1024

    private fun client(): Pair<OpenCloudClient, String> {
        val config = Settings.config.value
        if (!config.complete) throw OpenCloudException("OpenCloud ist noch nicht eingerichtet.")
        return OpenCloudClient(config.serverUrl, config.user, config.token) to config.spaceUrl
    }

    /**
     * Ein freier, sprechender Ordner für die Anhänge einer Notiz: „Anhänge/2026-12-03 Titel“,
     * gibt es den schon, „… (2)“, „… (3)“.
     */
    suspend fun newFolder(title: String, created: java.time.LocalDateTime): String = withContext(Dispatchers.IO) {
        val (client, space) = client()
        val base = "$ATTACHMENT_FOLDER/${attachmentFolderName(title, created)}"
        for (n in 1..99) {
            val candidate = if (n == 1) base else "$base ($n)"
            if (!client.exists(space, candidate)) return@withContext candidate
        }
        throw OpenCloudException("Kein freier Ordnername für die Anhänge gefunden.")
    }

    /** Lädt die gewählte Datei [uri] in den Anhang-Ordner [folder] hoch. */
    suspend fun upload(context: Context, folder: String, uri: Uri): Attachment = withContext(Dispatchers.IO) {
        val resolver = context.contentResolver
        var display = "Anhang"
        var size = -1L
        resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE), null, null, null)?.use { c ->
            if (c.moveToFirst()) {
                c.getString(0)?.let { display = it }
                if (!c.isNull(1)) size = c.getLong(1)
            }
        }
        if (size > MAX_BYTES) throw OpenCloudException("Die Datei ist zu groß (höchstens ${MAX_BYTES / 1024 / 1024} MB).")
        val type = resolver.getType(uri) ?: mimeOf(display)
        var name = safeName(display)
        // Name ohne Endung (manche Dateiauswahlen liefern das): Endung aus dem Typ ergänzen
        if (!name.contains('.')) MimeTypeMap.getSingleton().getExtensionFromMimeType(type)?.let { name = "$name.$it" }
        val bytes = resolver.openInputStream(uri)?.use { input ->
            val out = java.io.ByteArrayOutputStream()
            val buffer = ByteArray(64 * 1024)
            while (true) {
                val n = input.read(buffer)
                if (n < 0) break
                out.write(buffer, 0, n)
                if (out.size() > MAX_BYTES) throw OpenCloudException("Die Datei ist zu groß (höchstens ${MAX_BYTES / 1024 / 1024} MB).")
            }
            out.toByteArray()
        } ?: throw OpenCloudException("Die Datei ließ sich nicht lesen.")
        val (client, space) = client()
        val path = client.upload(space, folder, name, bytes, type)
        val attachment = Attachment(path.substringAfterLast('/'), linkPath(path))
        // gleich zwischenspeichern: so öffnet sich die eigene Datei auch ohne Netz
        cacheFile(context, attachment).let { f -> f.parentFile?.mkdirs(); f.writeBytes(bytes) }
        attachment
    }

    /** Die Datei auf dem Gerät – lädt sie beim ersten Mal herunter. */
    suspend fun fetch(context: Context, a: Attachment): File = withContext(Dispatchers.IO) {
        val file = cacheFile(context, a)
        if (!file.exists()) {
            val (client, space) = client()
            client.download(space, a.path, file)
        }
        file
    }

    /** Öffnet die Datei mit einer passenden App (PDF-Anzeige, Galerie …). Liefert false, wenn es keine gibt. */
    fun open(context: Context, a: Attachment, file: File): Boolean {
        val uri = FileProvider.getUriForFile(context, context.packageName + ".files", file)
        val intent = Intent(Intent.ACTION_VIEW).setDataAndType(uri, mimeOf(a.name))
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
        return try {
            context.startActivity(Intent.createChooser(intent, a.name).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            true
        } catch (_: ActivityNotFoundException) {
            false
        }
    }

    /** Verkleinertes Vorschaubild (längste Seite etwa [maxSide] Pixel), richtig gedreht. */
    suspend fun thumbnail(file: File, maxSide: Int = 1200): Bitmap? = withContext(Dispatchers.IO) {
        runCatching {
            if (Build.VERSION.SDK_INT >= 28) {
                ImageDecoder.decodeBitmap(ImageDecoder.createSource(file)) { decoder, info, _ ->
                    val longest = maxOf(info.size.width, info.size.height)
                    if (longest > maxSide) {
                        val scale = maxSide.toFloat() / longest
                        decoder.setTargetSize((info.size.width * scale).toInt().coerceAtLeast(1), (info.size.height * scale).toInt().coerceAtLeast(1))
                    }
                }
            } else {
                val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
                BitmapFactory.decodeFile(file.path, bounds)
                var sample = 1
                while (maxOf(bounds.outWidth, bounds.outHeight) / (sample * 2) >= maxSide) sample *= 2
                BitmapFactory.decodeFile(file.path, BitmapFactory.Options().apply { inSampleSize = sample })
            }
        }.getOrNull()
    }

    /** Was zum Einladen nötig ist: die Kennung der Datei, die erlaubten Rollen und ob Gäste erlaubt sind. */
    data class InviteSetup(val itemId: String, val roles: List<OpenCloudClient.ShareRole>, val guestsEnabled: Boolean?)

    suspend fun inviteSetup(a: Attachment): InviteSetup = withContext(Dispatchers.IO) {
        val config = Settings.config.value
        val (client, space) = client()
        val itemId = client.fileId(space, a.path)
        InviteSetup(itemId, client.shareRoles(config.spaceId, itemId), client.guestInvitesEnabled())
    }

    /** Lädt [email] zur Datei ein; OpenCloud verschickt die Mail mit dem persönlichen Link. */
    suspend fun invite(itemId: String, email: String, roleId: String, days: Int) = withContext(Dispatchers.IO) {
        val (client, _) = client()
        val expires = if (days > 0) java.time.LocalDate.now().plusDays(days.toLong()) else null
        client.inviteByMail(Settings.config.value.spaceId, itemId, email, roleId, expires)
    }

    /** E-Mail-Adressen aus einer Eingabe wie „anna@example.org, bob@example.org“. */
    fun parseEmails(input: String): List<String> =
        input.split(Regex("[\\s,;]+")).map { it.trim().trim('<', '>') }.filter { it.isNotEmpty() }.distinctBy { it.lowercase() }

    fun isEmail(s: String): Boolean = Regex("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$").matches(s)

    fun cacheFile(context: Context, a: Attachment): File =
        File(File(context.cacheDir, "attachments"), OpenCloudClient.splitPath(a.path).joinToString("/"))

    fun mimeOf(name: String): String =
        MimeTypeMap.getSingleton().getMimeTypeFromExtension(name.substringAfterLast('.', "").lowercase()) ?: "application/octet-stream"

    /**
     * Dateiname, der sich gefahrlos als Link in Markdown und als Pfad in OpenCloud schreiben lässt:
     * Buchstaben (auch Umlaute), Ziffern, Punkt, Minus und Unterstrich; alles andere wird zu „-“.
     */
    fun safeName(display: String): String {
        val ext = display.substringAfterLast('.', "").takeIf { it.isNotEmpty() && it.length <= 5 && it != display }?.lowercase()
        val base = (if (ext != null) display.dropLast(ext.length + 1) else display)
            .replace(Regex("[^\\p{L}\\p{N}._-]+"), "-").replace(Regex("-{2,}"), "-").trim('-', '.', '_').take(80)
            .ifEmpty { "Anhang" }
        return if (ext != null) "$base.${ext.replace(Regex("[^a-z0-9]"), "")}" else base
    }
}
