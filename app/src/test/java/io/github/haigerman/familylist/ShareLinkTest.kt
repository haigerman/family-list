package io.github.haigerman.familylist

import io.github.haigerman.familylist.cloud.OpenCloudClient
import io.github.haigerman.familylist.cloud.OpenCloudException
import io.github.haigerman.familylist.data.Attachment
import io.github.haigerman.familylist.data.Attachments
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Before
import org.junit.Test
import java.time.LocalDate

/** Freigabe-Link: Kennung per WebDAV holen, Link über die Graph-API anlegen (wie OpenCloud/libregraph). */
class ShareLinkTest {
    private val server = MockWebServer()
    private val requests = ArrayList<Pair<String, String>>()
    private var linkResponse = MockResponse().setResponseCode(200)
        .setBody("""{"id":"p1","hasPassword":true,"link":{"type":"view","webUrl":"https://cloud.test/s/AbCdEf"}}""")
    private val fileId = "storage-users-1\$space-1!item-9"
    private val space get() = "http://127.0.0.1:${server.port}/dav/spaces/storage-users-1\$space-1"

    @Before fun start() {
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val path = request.requestUrl!!.encodedPath
                synchronized(requests) { requests += "${request.method} $path" to request.body.readUtf8() }
                return when (request.method) {
                    "PROPFIND" -> if (path.endsWith("/Liste.pdf")) MockResponse().setResponseCode(207).setBody(
                        """<?xml version="1.0"?><d:multistatus xmlns:d="DAV:" xmlns:oc="http://owncloud.org/ns"><d:response>""" +
                            """<d:href>/x</d:href><d:propstat><d:prop><oc:fileid>$fileId</oc:fileid></d:prop></d:propstat></d:response></d:multistatus>""",
                    ) else MockResponse().setResponseCode(404)
                    "POST" -> linkResponse
                    else -> MockResponse().setResponseCode(400)
                }
            }
        }
        server.start()
    }

    @After fun stop() = server.shutdown()

    private fun client() = OpenCloudClient("http://127.0.0.1:${server.port}", "anna", "t")

    @Test fun createsAPasswordProtectedViewLink() {
        val url = client().createShareLink("storage-users-1\$space-1", space, "Anhänge/2026-12-03%20Einkauf/Liste.pdf", "Geheim-123", LocalDate.of(2027, 1, 4))
        assertEquals("https://cloud.test/s/AbCdEf", url)
        val (line, body) = requests.last()
        // Kennungen mit $ und ! kodiert als je ein Pfadteil
        assertEquals("POST /graph/v1beta1/drives/storage-users-1%24space-1/items/storage-users-1%24space-1%21item-9/createLink", line)
        val json = JSONObject(body)
        assertEquals("view", json.getString("type"))
        assertEquals("Geheim-123", json.getString("password"))
        assertTrue(json.getString("expirationDateTime").startsWith("2027-01-0"))
        // die Datei selbst wurde unter ihrem echten Namen gesucht (Leerzeichen im Ordner)
        assertTrue(requests.first().first.startsWith("PROPFIND /dav/spaces/storage-users-1\$space-1/Anh%C3%A4nge/2026-12-03%20Einkauf/Liste.pdf"))
    }

    @Test fun explainsOpenCloudErrors() {
        linkResponse = MockResponse().setResponseCode(400).setBody("""{"error":{"code":"invalidRequest","message":"password protection is enforced"}}""")
        try {
            client().createShareLink("d", space, "Anhänge/x/Liste.pdf", "pw", null)
            fail()
        } catch (e: OpenCloudException) {
            assertEquals("OpenCloud: password protection is enforced", e.message)
        }
        try {
            client().createShareLink("d", space, "Anhänge/x/Fehlt.pdf", "pw", null)
            fail()
        } catch (e: OpenCloudException) {
            assertTrue(e.message!!.contains("gibt es in OpenCloud nicht mehr"))
        }
    }

    @Test fun passwordsMeetOpenCloudsDefaultPolicy() {
        repeat(200) {
            val pw = Attachments.sharePassword()
            assertEquals(16, pw.length)
            assertTrue(pw.any { it.isUpperCase() } && pw.any { it.isLowerCase() } && pw.any { it.isDigit() } && pw.any { it in "!#+-_?" })
        }
    }

    @Test fun mailText() {
        val share = Attachments.Share("https://cloud.test/s/x", "Pw-1234", LocalDate.of(2027, 1, 4))
        val (subject, body) = Attachments.shareMail(Attachment("Liste.pdf", "Anhänge/x/Liste.pdf"), share, true, "David")
        assertEquals("Freigabe: Liste.pdf", subject)
        assertTrue(body.contains("https://cloud.test/s/x") && body.contains("Passwort: Pw-1234") && body.contains("4. Januar 2027") && body.endsWith("David"))
        val (_, without) = Attachments.shareMail(Attachment("Liste.pdf", "p"), share, false, "")
        assertTrue(!without.contains("Pw-1234") && without.contains("getrennt"))
    }
}
