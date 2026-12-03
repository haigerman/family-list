package io.github.haigerman.familylist

import io.github.haigerman.familylist.cloud.OpenCloudClient
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.After
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

/** Anhänge gegen einen nachgebauten OpenCloud-Space: Ordner anlegen, nie überschreiben, laden, löschen. */
class AttachmentUploadTest {
    @get:Rule val tmp = TemporaryFolder()
    private val server = MockWebServer()
    private val folders = HashSet<String>()
    private val files = HashMap<String, ByteArray>()
    private val prefix = "/dav/spaces/s1"
    private val space get() = "http://127.0.0.1:${server.port}$prefix"
    private fun client() = OpenCloudClient("http://127.0.0.1:${server.port}", "anna", "t")

    @Before fun start() {
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse = synchronized(files) {
                val url = request.requestUrl!!
                val rel = url.pathSegments.drop(3).joinToString("/") // ohne dav/spaces/s1
                val parent = rel.substringBeforeLast('/', "")
                fun reply(code: Int) = MockResponse().setResponseCode(code)
                when (request.method) {
                    "MKCOL" -> when {
                        rel in folders -> reply(405)
                        parent.isNotEmpty() && parent !in folders -> reply(409)
                        else -> { folders += rel; reply(201) }
                    }
                    "PUT" -> when {
                        parent.isNotEmpty() && parent !in folders -> reply(409)
                        rel in files && request.getHeader("If-None-Match") == "*" -> reply(412)
                        else -> { files[rel] = request.body.readByteArray(); reply(201) }
                    }
                    "PROPFIND" -> reply(if (rel.isEmpty() || rel in folders || rel in files) 207 else 404)
                    "GET" -> files[rel]?.let { MockResponse().setResponseCode(200).setBody(okio.Buffer().write(it)) } ?: reply(404)
                    "DELETE" -> {
                        val gone = files.keys.filter { it == rel || it.startsWith("$rel/") } + folders.filter { it == rel || it.startsWith("$rel/") }
                        files.keys.removeAll(gone.toSet()); folders.removeAll(gone.toSet())
                        reply(if (gone.isEmpty()) 404 else 204)
                    }
                    else -> reply(400)
                }
            }
        }
        server.start()
    }

    @After fun stop() = server.shutdown()

    @Test fun uploadNeverOverwritesAndRoundTrips() {
        val c = client()
        assertEquals("Anhänge/n1/Liste.pdf", c.upload(space, "Anhänge/n1", "Liste.pdf", byteArrayOf(1, 2, 3), "application/pdf"))
        assertTrue("Anhänge" in folders && "Anhänge/n1" in folders)
        assertEquals("Anhänge/n1/Liste-2.pdf", c.upload(space, "Anhänge/n1", "Liste.pdf", byteArrayOf(9), "application/pdf"))
        assertArrayEquals(byteArrayOf(1, 2, 3), files["Anhänge/n1/Liste.pdf"])

        val out = tmp.newFile("x.pdf")
        c.download(space, "Anhänge/n1/Liste-2.pdf", out)
        assertArrayEquals(byteArrayOf(9), out.readBytes())

        assertTrue(c.exists(space, "Anhänge/n1"))
        assertTrue(!c.exists(space, "Anhänge/2026-12-03 Neu"))
        assertEquals("Anhänge/2026-12-03 Neu/a b.pdf", c.upload(space, "Anhänge/2026-12-03 Neu", "a b.pdf", byteArrayOf(5), "application/pdf"))
        assertTrue(c.exists(space, "Anhänge/2026-12-03 Neu"))

        c.delete(space, "Anhänge/2026-12-03 Neu")
        c.delete(space, "Anhänge/n1")
        c.delete(space, "Anhänge/n1") // gibt es nicht mehr: kein Fehler
        assertTrue(files.isEmpty())
    }
}
