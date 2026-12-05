package io.github.haigerman.familylist.cloud

import okhttp3.Credentials
import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.io.IOException
import java.net.UnknownHostException
import java.util.concurrent.TimeUnit
import javax.net.ssl.SSLException

open class OpenCloudException(message: String, cause: Throwable? = null) : IOException(message, cause)

/** Die Datei wurde inzwischen von jemand anderem geändert – neu lesen und noch einmal versuchen. */
class ConflictException : OpenCloudException("Die Datei wurde gerade von jemand anderem geändert.")

/** Ein Space, wie ihn OpenCloud meldet. */
data class Space(val id: String, val name: String, val webDavUrl: String)

/** Ergebnis von [OpenCloudClient.read]. */
class Fetched(
    /** Inhalt; null, wenn es die Datei noch nicht gibt oder sie unverändert ist. */
    val text: String?,
    val etag: String?,
    /** Die Datei ist seit dem bekannten Stand unverändert. */
    val notModified: Boolean = false,
)

/**
 * Liest und schreibt Textdateien per WebDAV in einem OpenCloud-Space. Anmeldung mit
 * Benutzername und App-Token (in OpenCloud unter Einstellungen → App-Tokens erzeugt).
 */
class OpenCloudClient(
    serverUrl: String,
    user: String,
    token: String,
    private val http: OkHttpClient = defaultClient,
) {
    private val base: HttpUrl = parseServerUrl(serverUrl)
        ?: throw OpenCloudException("Die OpenCloud-Adresse ist ungültig.")
    private val auth = Credentials.basic(user, token, Charsets.UTF_8)

    /** Die Spaces (Projekt-Bereiche), auf die der Benutzer Zugriff hat – alphabetisch. */
    fun listSpaces(): List<Space> {
        val url = base.newBuilder().addPathSegments("graph/v1.0/me/drives").build()
        execute(Request.Builder().url(url).get()).use { r ->
            if (r.code != 200) throw failure(r.code, "Spaces lesen")
            val drives = try {
                JSONObject(r.body?.string().orEmpty()).optJSONArray("value")
            } catch (e: Exception) {
                throw OpenCloudException("Die Antwort der OpenCloud ließ sich nicht lesen.", e)
            }
            val spaces = ArrayList<Space>()
            for (i in 0 until (drives?.length() ?: 0)) {
                val drive = drives!!.optJSONObject(i) ?: continue
                if (drive.optString("driveType") != "project") continue
                val root = drive.optJSONObject("root") ?: continue
                // deaktivierte Spaces tragen einen „deleted“-Vermerk
                if (root.has("deleted")) continue
                val dav = root.optString("webDavUrl").trimEnd('/')
                if (dav.toHttpUrlOrNull() == null) continue
                spaces += Space(drive.optString("id"), drive.optString("name").ifBlank { "Space" }, dav)
            }
            val collator = java.text.Collator.getInstance(java.util.Locale.GERMAN)
            return spaces.sortedWith { a, b -> collator.compare(a.name, b.name) }
        }
    }

    /** Prüft, ob der Space erreichbar ist. */
    fun checkSpace(spaceUrl: String) {
        execute(Request.Builder().url(spaceRoot(spaceUrl)).method("PROPFIND", null).header("Depth", "0")).use { r ->
            if (r.code != 207 && r.code != 200) throw failure(r.code, "Verbindung")
        }
    }

    /**
     * Liest die Datei [name] aus dem Space. Mit [knownEtag] antwortet OpenCloud nur mit dem
     * Inhalt, wenn sich die Datei seither geändert hat.
     */
    fun read(spaceUrl: String, name: String, knownEtag: String? = null): Fetched {
        val request = Request.Builder().url(file(spaceUrl, name)).get()
        if (knownEtag != null) request.header("If-None-Match", knownEtag)
        execute(request).use { r ->
            return when (r.code) {
                200 -> Fetched(r.body?.string().orEmpty(), etagOf(r))
                304 -> Fetched(null, knownEtag, notModified = true)
                404 -> Fetched(null, null)
                else -> throw failure(r.code, "Lesen")
            }
        }
    }

    /**
     * Schreibt die Datei [name]. [etag] ist der Stand, auf dem die Änderung beruht; [create] heißt,
     * die Datei gab es noch nicht. Hat sie sich inzwischen geändert (oder hat sie inzwischen jemand
     * angelegt), gibt es eine [ConflictException]. Liefert den neuen Stand.
     */
    fun write(spaceUrl: String, name: String, text: String, etag: String?, create: Boolean): String? {
        val body = text.toByteArray(Charsets.UTF_8).toRequestBody("text/markdown; charset=utf-8".toMediaType())
        val request = Request.Builder().url(file(spaceUrl, name)).put(body)
        if (create) request.header("If-None-Match", "*") else if (etag != null) request.header("If-Match", etag)
        execute(request).use { r ->
            return when (r.code) {
                200, 201, 204 -> etagOf(r)
                412 -> throw ConflictException()
                423 -> throw OpenCloudException("Die Datei ist in OpenCloud gerade gesperrt (wird sie dort bearbeitet?).")
                else -> throw failure(r.code, "Speichern")
            }
        }
    }

    /**
     * Lädt eine Datei in den Ordner [folder] (relativ zum Space, z. B. „Anhänge/k3f9x2ab“) hoch;
     * fehlende Ordner werden angelegt. Gibt es den Namen dort schon, wird „-2“, „-3“ … angehängt –
     * vorhandene Dateien werden nie überschrieben. Liefert den Pfad der Datei im Space.
     */
    fun upload(spaceUrl: String, folder: String, fileName: String, bytes: ByteArray, contentType: String): String {
        val segments = splitPath(folder)
        val base = fileName.substringBeforeLast('.', fileName)
        val ext = fileName.substringAfterLast('.', "").let { if (it.isEmpty() || it == fileName) "" else ".$it" }
        var name = fileName
        var created = false
        for (n in 2..50) {
            val target = segments + name
            var code = put(spaceUrl, target, bytes, contentType)
            if ((code == 404 || code == 409) && !created) {
                createFolders(spaceUrl, segments)
                created = true
                code = put(spaceUrl, target, bytes, contentType)
            }
            when (code) {
                200, 201, 204 -> return target.joinToString("/")
                412 -> name = "$base-$n$ext"
                507 -> throw OpenCloudException("Der Speicherplatz in OpenCloud ist voll.")
                else -> throw failure(code, "Hochladen")
            }
        }
        throw OpenCloudException("Hochladen fehlgeschlagen: zu viele Dateien mit diesem Namen.")
    }

    /** Lädt die Datei [path] (relativ zum Space) nach [to] herunter. */
    fun download(spaceUrl: String, path: String, to: java.io.File) {
        execute(Request.Builder().url(child(spaceUrl, splitPath(path))).get()).use { r ->
            if (r.code == 404) throw OpenCloudException("Die Datei gibt es in OpenCloud nicht mehr.")
            if (r.code != 200) throw failure(r.code, "Herunterladen")
            to.parentFile?.mkdirs()
            val tmp = java.io.File(to.path + ".part")
            r.body!!.byteStream().use { input -> tmp.outputStream().use { input.copyTo(it) } }
            if (!tmp.renameTo(to)) {
                to.delete()
                tmp.renameTo(to)
            }
        }
    }

    /** Interne Kennung einer Datei im Space (WebDAV-Eigenschaft oc:fileid) – nötig für Freigaben. */
    fun fileId(spaceUrl: String, path: String): String {
        val body = PROPFIND_FILEID.toRequestBody("application/xml; charset=utf-8".toMediaType())
        execute(Request.Builder().url(child(spaceUrl, splitPath(path))).method("PROPFIND", body).header("Depth", "0")).use { r ->
            if (r.code == 404) throw OpenCloudException("Die Datei gibt es in OpenCloud nicht mehr.")
            if (r.code != 207 && r.code != 200) throw failure(r.code, "Datei suchen")
            return parseFileId(r.body?.string().orEmpty())
                ?: throw OpenCloudException("OpenCloud hat keine Kennung für die Datei geliefert.")
        }
    }

    /** Eine Rolle, die man bei einer Freigabe vergeben kann („Kann anzeigen“ …), wie OpenCloud sie für die Datei anbietet. */
    data class ShareRole(val id: String, val name: String, val description: String)

    /**
     * Die Rollen, die OpenCloud für eine Freigabe der Datei [itemId] erlaubt – die schwächste zuerst.
     * Die Namen kommen von OpenCloud (auf Deutsch, wenn der Server sie übersetzt).
     */
    fun shareRoles(driveId: String, itemId: String): List<ShareRole> {
        val url = item(driveId, itemId).newBuilder().addPathSegment("permissions").build()
        execute(Request.Builder().url(url).get().header("Accept-Language", "de")).use { r ->
            val text = r.body?.string().orEmpty()
            if (r.code != 200) throw graphFailure(r.code, text, "Rollen lesen")
            val arr = runCatching { JSONObject(text).optJSONArray("@libre.graph.permissions.roles.allowedValues") }.getOrNull()
                ?: return emptyList()
            return (0 until arr.length()).mapNotNull { arr.optJSONObject(it) }
                .sortedBy { it.optInt("@libre.graph.weight", Int.MAX_VALUE) }
                .map { ShareRole(it.optString("id"), it.optString("displayName").ifBlank { it.optString("id") }, it.optString("description")) }
                .filter { it.id.isNotBlank() }
        }
    }

    /**
     * Lädt eine Person per E-Mail zur Freigabe der Datei [itemId] ein („Guest Feature“ ab OpenCloud 9).
     * OpenCloud schickt ihr selbst eine Mail mit einem persönlichen Link; ein Konto braucht sie nicht.
     * Wie die Weboberfläche: Empfänger nur mit der Adresse, sonst lehnt OpenCloud ab.
     */
    fun inviteByMail(driveId: String, itemId: String, email: String, roleId: String, expires: java.time.LocalDate?) {
        val url = item(driveId, itemId).newBuilder().addPathSegment("invite").build()
        val json = JSONObject()
            .put("recipients", org.json.JSONArray().put(JSONObject().put("email", email.trim())))
            .put("roles", org.json.JSONArray().put(roleId))
        expires?.let {
            json.put("expirationDateTime", it.atTime(23, 59, 59).atZone(java.time.ZoneId.systemDefault()).toInstant().toString())
        }
        val body = json.toString().toRequestBody("application/json; charset=utf-8".toMediaType())
        execute(Request.Builder().url(url).post(body).header("Accept-Language", "de")).use { r ->
            if (r.code !in 200..299) throw graphFailure(r.code, r.body?.string().orEmpty(), "Einladen")
        }
    }

    /**
     * Sind Einladungen per E-Mail (Gäste) in dieser OpenCloud eingeschaltet? null: unbekannt
     * (ältere Version oder keine Antwort) – dann einfach versuchen.
     */
    fun guestInvitesEnabled(): Boolean? {
        val url = base.newBuilder().addPathSegments("ocs/v1.php/cloud/capabilities").addQueryParameter("format", "json").build()
        return try {
            execute(Request.Builder().url(url).get().header("OCS-APIREQUEST", "true")).use { r ->
                if (r.code != 200) return null
                val sharing = JSONObject(r.body?.string().orEmpty()).optJSONObject("ocs")?.optJSONObject("data")
                    ?.optJSONObject("capabilities")?.optJSONObject("files_sharing") ?: return null
                sharing.optJSONObject("guest_links")?.let { if (it.has("enabled")) it.optBoolean("enabled") else null } ?: false
            }
        } catch (_: Exception) {
            // keine oder unlesbare Antwort: unbekannt – Einladen trotzdem versuchen
            null
        }
    }

    private fun item(driveId: String, itemId: String): HttpUrl {
        if (driveId.isBlank()) throw OpenCloudException("Die Kennung des Space fehlt – bitte in den Einstellungen den Space neu wählen.")
        return base.newBuilder().addPathSegments("graph/v1beta1/drives").addEncodedPathSegment(encodeId(driveId))
            .addPathSegment("items").addEncodedPathSegment(encodeId(itemId)).build()
    }

    /** Fehlermeldung der Graph-API („error.message“) verständlich weitergeben. */
    private fun graphFailure(code: Int, body: String, action: String): OpenCloudException {
        val message = runCatching { JSONObject(body).getJSONObject("error").optString("message") }.getOrNull()
        return if (!message.isNullOrBlank()) OpenCloudException("OpenCloud: $message") else failure(code, action)
    }

    /** Gibt es diese Datei oder diesen Ordner im Space? */
    fun exists(spaceUrl: String, path: String): Boolean =
        execute(Request.Builder().url(child(spaceUrl, splitPath(path))).method("PROPFIND", null).header("Depth", "0")).use { r ->
            when (r.code) {
                200, 207 -> true
                404 -> false
                else -> throw failure(r.code, "Prüfen")
            }
        }

    /** Löscht eine Datei oder einen Ordner samt Inhalt. Gibt es ihn nicht (mehr), ist das kein Fehler. */
    fun delete(spaceUrl: String, path: String) {
        execute(Request.Builder().url(child(spaceUrl, splitPath(path))).delete()).use { r ->
            if (r.code !in setOf(200, 204, 404)) throw failure(r.code, "Löschen")
        }
    }

    // ------------------------------------------------------------------

    private fun put(spaceUrl: String, segments: List<String>, bytes: ByteArray, contentType: String): Int =
        execute(
            Request.Builder().url(child(spaceUrl, segments)).put(bytes.toRequestBody(contentType.toMediaType()))
                .header("If-None-Match", "*"),
        ).use { it.code }

    private fun createFolders(spaceUrl: String, segments: List<String>) {
        for (depth in 1..segments.size) {
            val code = execute(Request.Builder().url(child(spaceUrl, segments.take(depth))).method("MKCOL", null)).use { it.code }
            // 405: gibt es schon
            if (code != 201 && code != 405) throw failure(code, "Ordner anlegen")
        }
    }

    private fun child(spaceUrl: String, segments: List<String>): HttpUrl {
        val b = spaceRoot(spaceUrl).newBuilder()
        for (s in segments) b.addPathSegment(s)
        return b.build()
    }

    private fun etagOf(r: okhttp3.Response): String? = (r.header("ETag") ?: r.header("OC-ETag"))?.takeIf { it.isNotBlank() }

    private fun spaceRoot(spaceUrl: String): HttpUrl =
        spaceUrl.trimEnd('/').toHttpUrlOrNull() ?: throw OpenCloudException("Die Adresse des Space ist ungültig.")

    private fun file(spaceUrl: String, name: String): HttpUrl = spaceRoot(spaceUrl).newBuilder().addPathSegment(name).build()

    private fun execute(builder: Request.Builder): okhttp3.Response {
        try {
            return http.newCall(builder.header("Authorization", auth).build()).execute()
        } catch (e: UnknownHostException) {
            throw OpenCloudException("OpenCloud nicht gefunden – Adresse und Internetverbindung prüfen.", e)
        } catch (e: SSLException) {
            throw OpenCloudException("Keine sichere Verbindung zur OpenCloud möglich (${e.message}).", e)
        } catch (e: IOException) {
            throw OpenCloudException("OpenCloud nicht erreichbar (${e.message ?: e.javaClass.simpleName}).", e)
        }
    }

    private fun failure(code: Int, action: String): OpenCloudException = OpenCloudException(
        when (code) {
            401 -> "Anmeldung abgelehnt – Benutzername und App-Token prüfen."
            403 -> "Kein Zugriff auf diesen Space in OpenCloud."
            404 -> "Unter dieser Adresse wurde keine OpenCloud gefunden."
            507 -> "Der Speicherplatz in OpenCloud ist voll."
            else -> "$action fehlgeschlagen (HTTP $code)."
        }
    )

    companion object {
        private const val PROPFIND_FILEID =
            """<?xml version="1.0" encoding="utf-8"?><d:propfind xmlns:d="DAV:" xmlns:oc="http://owncloud.org/ns"><d:prop><oc:fileid/></d:prop></d:propfind>"""

        /** oc:fileid aus einer PROPFIND-Antwort (Depth 0). */
        fun parseFileId(xml: String): String? =
            Regex("<(?:[A-Za-z0-9_-]+:)?fileid[^>]*>([^<]+)</").find(xml)?.groupValues?.get(1)?.trim()?.takeIf { it.isNotEmpty() }

        /** Kennungen wie „storage-users-1${'$'}abc!def“ als ein Pfadteil: ${'$'} und ! kodiert. */
        private fun encodeId(id: String): String = java.net.URLEncoder.encode(id, "UTF-8").replace("+", "%20")

        private val defaultClient: OkHttpClient by lazy {
            OkHttpClient.Builder()
                .connectTimeout(15, TimeUnit.SECONDS)
                .readTimeout(30, TimeUnit.SECONDS)
                .writeTimeout(30, TimeUnit.SECONDS)
                .build()
        }

        /**
         * Zerlegt einen Pfad im Space („Anhänge/k3f9x2ab/Liste.pdf“) in seine Teile. Prozent-kodierte
         * Zeichen (von Hand geschriebene Links wie „Foto%20Laden.jpg“) werden zurückübersetzt;
         * „..“ und „.“ fallen weg, damit kein Pfad aus dem Space herausführt.
         */
        fun splitPath(path: String): List<String> =
            path.replace('\\', '/').split('/').map { seg ->
                if (seg.contains('%')) runCatching { java.net.URLDecoder.decode(seg.replace("+", "%2B"), "UTF-8") }.getOrDefault(seg) else seg
            }.map { it.trim() }.filter { it.isNotEmpty() && it != "." && it != ".." }

        /** Ergänzt `https://`, wenn kein Schema angegeben ist, und entfernt Schrägstriche am Ende. */
        fun parseServerUrl(input: String): HttpUrl? {
            var s = input.trim().trimEnd('/')
            if (s.isEmpty()) return null
            if (!s.contains("://")) s = "https://$s"
            return s.toHttpUrlOrNull()
        }
    }
}
