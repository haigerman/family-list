package io.github.haigerman.familylist

import io.github.haigerman.familylist.cloud.OpenCloudClient
import io.github.haigerman.familylist.cloud.OpenCloudException
import io.github.haigerman.familylist.data.Attachments
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Before
import org.junit.Test
import java.time.LocalDate

/**
 * Einladen per Mail wie die OpenCloud-Weboberfläche (InviteCollaboratorForm.vue): Empfänger nur mit
 * „email“, Rolle aus „@libre.graph.permissions.roles.allowedValues“ der Datei.
 */
class InviteTest {
    private val server = MockWebServer()
    private val requests = ArrayList<Triple<String, String, String?>>()
    private var inviteResponse = MockResponse().setResponseCode(200)
        .setBody("""{"value":[{"id":"perm-1","roles":["b1e2218d-eef8-4d4c-b82d-0f1a1b48f3b5"]}]}""")
    private var capabilities = """{"ocs":{"data":{"capabilities":{"files_sharing":{"guest_links":{"enabled":true}}}}}}"""
    private val drive = "storage-users-1\$space-1"
    private val item = "storage-users-1\$space-1!item-9"

    @Before fun start() {
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val path = request.requestUrl!!.encodedPath
                synchronized(requests) { requests += Triple("${request.method} $path", request.body.readUtf8(), request.getHeader("Accept-Language")) }
                return when {
                    request.method == "PROPFIND" -> MockResponse().setResponseCode(207).setBody(
                        """<d:multistatus xmlns:d="DAV:" xmlns:oc="http://owncloud.org/ns"><d:response><d:propstat><d:prop><oc:fileid>$item</oc:fileid></d:prop></d:propstat></d:response></d:multistatus>""",
                    )
                    path.endsWith("/permissions") -> MockResponse().setResponseCode(200).setBody(
                        """{"value":[],"@libre.graph.permissions.roles.allowedValues":[
                           {"id":"2d00ce52-1fc2-4dbc-8b95-a73b73395f5a","displayName":"Kann bearbeiten","description":"Ansehen, herunterladen und bearbeiten.","@libre.graph.weight":2},
                           {"id":"b1e2218d-eef8-4d4c-b82d-0f1a1b48f3b5","displayName":"Kann anzeigen","description":"Ansehen und herunterladen.","@libre.graph.weight":1}]}""",
                    )
                    path.endsWith("/invite") -> inviteResponse
                    path.startsWith("/ocs/v1.php/cloud/capabilities") -> MockResponse().setResponseCode(200).setBody(capabilities)
                    else -> MockResponse().setResponseCode(404)
                }
            }
        }
        server.start()
    }

    @After fun stop() = server.shutdown()

    private fun client() = OpenCloudClient("http://127.0.0.1:${server.port}", "anna", "t")
    private val space get() = "http://127.0.0.1:${server.port}/dav/spaces/$drive"

    @Test fun invitesByMailLikeTheWebClient() {
        val c = client()
        val id = c.fileId(space, "Anhänge/2026-12-05%20Urlaub/Foto.jpg")
        assertEquals(item, id)
        val roles = c.shareRoles(drive, id)
        // schwächste Rolle zuerst, Namen von OpenCloud
        assertEquals(listOf("Kann anzeigen", "Kann bearbeiten"), roles.map { it.name })
        assertEquals(true, c.guestInvitesEnabled())

        c.inviteByMail(drive, id, " oma@example.org ", roles[0].id, LocalDate.of(2027, 1, 4))
        val (line, body, lang) = requests.last()
        assertEquals("POST /graph/v1beta1/drives/storage-users-1%24space-1/items/storage-users-1%24space-1%21item-9/invite", line)
        assertEquals("de", lang)
        val json = JSONObject(body)
        // nur die Adresse – mit objectId/Typ dazu lehnt OpenCloud Gäste ab
        assertEquals("""{"email":"oma@example.org"}""", json.getJSONArray("recipients").getJSONObject(0).toString())
        assertEquals("b1e2218d-eef8-4d4c-b82d-0f1a1b48f3b5", json.getJSONArray("roles").getString(0))
        assertTrue(json.getString("expirationDateTime").startsWith("2027-01-0"))

        c.inviteByMail(drive, id, "bob@example.org", roles[1].id, null)
        assertTrue(!JSONObject(requests.last().second).has("expirationDateTime"))
    }

    @Test fun guestFeatureOffOrUnknown() {
        capabilities = """{"ocs":{"data":{"capabilities":{"files_sharing":{"guest_links":{"enabled":false}}}}}}"""
        assertEquals(false, client().guestInvitesEnabled())
        capabilities = """{"ocs":{"data":{"capabilities":{"files_sharing":{}}}}}"""
        assertEquals(false, client().guestInvitesEnabled()) // Version ohne Gäste
        capabilities = "kaputt"
        assertNull(client().guestInvitesEnabled())
    }

    @Test fun openCloudErrorsAreShown() {
        inviteResponse = MockResponse().setResponseCode(400)
            .setBody("""{"error":{"code":"invalidRequest","message":"guest sharing is disabled for this space"}}""")
        try {
            client().inviteByMail(drive, item, "x@example.org", "r", null)
            fail()
        } catch (e: OpenCloudException) {
            assertEquals("OpenCloud: guest sharing is disabled for this space", e.message)
        }
    }

    @Test fun emailInput() {
        assertEquals(listOf("a@x.de", "b@y.org"), Attachments.parseEmails(" a@x.de, b@y.org;A@x.de\n"))
        assertTrue(Attachments.isEmail("oma.erna@example.org"))
        assertTrue(!Attachments.isEmail("oma@") && !Attachments.isEmail("oma example.org"))
    }
}
