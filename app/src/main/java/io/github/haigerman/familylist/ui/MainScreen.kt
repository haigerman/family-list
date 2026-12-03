package io.github.haigerman.familylist.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.text.BasicText
import androidx.compose.foundation.text.TextAutoSize
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.repeatOnLifecycle
import io.github.haigerman.familylist.data.Settings
import io.github.haigerman.familylist.data.Store
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/** So oft holt die geöffnete App den Stand aus dem Space. */
private const val REFRESH_MS = 20_000L

@Composable
fun MainScreen(openPage: Pair<Int, Int>, onSettings: () -> Unit) {
    val config by Settings.config.collectAsStateWithLifecycle()
    val data by Store.data.collectAsStateWithLifecycle()
    val status by Store.status.collectAsStateWithLifecycle()
    val pager = rememberPagerState(pageCount = { 4 })
    val scope = rememberCoroutineScope()

    // solange die App offen ist, regelmäßig abgleichen
    val lifecycleOwner = LocalLifecycleOwner.current
    LaunchedEffect(lifecycleOwner) {
        lifecycleOwner.lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) {
            while (true) {
                Store.sync()
                delay(REFRESH_MS)
            }
        }
    }
    LaunchedEffect(openPage) { if (openPage.second >= 0) pager.scrollToPage(openPage.second) }

    val (statusText, statusBad) = when {
        !config.complete -> "OpenCloud ist noch nicht eingerichtet" to true
        status.error != null && status.pending > 0 ->
            "Kein Abgleich – ${if (status.pending == 1) "1 Änderung wartet" else "${status.pending} Änderungen warten"}" to true
        status.error != null -> status.error!! to true
        status.lastSync == 0L -> "Gleiche ab …" to false
        else -> "${config.spaceName.ifBlank { "Space" }} · Stand ${SimpleDateFormat("HH:mm", Locale.GERMAN).format(Date(status.lastSync))}" to false
    }

    Backdrop {
        Column(Modifier.fillMaxSize().imePadding()) {
            Row(
                Modifier.statusBarsPadding().padding(start = 24.dp, end = 12.dp, top = 20.dp, bottom = 8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(Modifier.weight(1f)) {
                    Text("Family List", fontSize = 30.sp, fontWeight = FontWeight.Light, color = MaterialTheme.colorScheme.onSurface)
                    Text(
                        statusText, fontSize = 14.sp, maxLines = 1, overflow = TextOverflow.Ellipsis,
                        color = if (statusBad) Coral else MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                SymbolButton("⚙", "Einstellungen", onClick = onSettings)
            }

            val missing = when {
                config.name.isBlank() && !config.complete -> "Name und OpenCloud einrichten" to "Damit die Familie deine Einträge sieht"
                !config.hasLogin -> "OpenCloud einrichten" to "Adresse, Benutzername und App-Token fehlen noch"
                !config.complete -> "Space wählen" to "Der gemeinsame Ort für die Listen fehlt noch"
                config.name.isBlank() -> "Deinen Namen festlegen" to "Damit dir Tasks zugeordnet werden können"
                else -> null
            }
            if (missing != null) {
                Surface(
                    color = Card, shape = RoundedCornerShape(20.dp), border = BorderStroke(1.dp, TileEdge),
                    modifier = Modifier
                        .padding(horizontal = 16.dp, vertical = 4.dp)
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(20.dp))
                        .clickable(onClick = onSettings),
                ) {
                    Row(Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f)) {
                            Text(missing.first, fontSize = 17.sp, color = MaterialTheme.colorScheme.onSurface)
                            Text(missing.second, fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                        Text("›", fontSize = 22.sp, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(start = 8.dp))
                    }
                }
            }

            val openItems = data.shop.count { !it.done }
            val openMine = data.tasks.count { !it.done }
            val today = rememberNow().toLocalDate()
            val nextBirthday = data.birthdays.minOfOrNull { io.github.haigerman.familylist.data.Birthdays.daysUntil(it, today) }
            Row(
                Modifier
                    .padding(horizontal = 16.dp, vertical = 8.dp)
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(22.dp))
                    .background(Card)
                    .border(1.dp, TileEdge, RoundedCornerShape(22.dp))
                    .padding(4.dp),
            ) {
                TabPill("Einkaufsliste", if (openItems > 0) "$openItems offen" else "", pager.currentPage == 0, Modifier.weight(1f)) { scope.launch { pager.animateScrollToPage(0) } }
                TabPill("Tasks", if (openMine > 0) "$openMine offen" else "", pager.currentPage == 1, Modifier.weight(1f)) { scope.launch { pager.animateScrollToPage(1) } }
                TabPill(
                    "Geburtstage",
                    nextBirthday?.let { if (it == 0L) "heute 🎂" else io.github.haigerman.familylist.data.Birthdays.whenLabel(it) } ?: "",
                    pager.currentPage == 2, Modifier.weight(1f),
                ) { scope.launch { pager.animateScrollToPage(2) } }
                val noteCount = myNotes(data, config.name).size
                TabPill(
                    "Notizen", when (noteCount) { 0 -> ""; 1 -> "1 Notiz"; else -> "$noteCount Notizen" },
                    pager.currentPage == 3, Modifier.weight(1f),
                ) { scope.launch { pager.animateScrollToPage(3) } }
            }

            HorizontalPager(state = pager, modifier = Modifier.weight(1f), beyondViewportPageCount = 1) { page ->
                when (page) {
                    0 -> ShopTab(data, config.name)
                    1 -> TasksTab(data, config.name)
                    2 -> BirthdaysTab(data, config.name)
                    else -> NotesTab(data, config.name)
                }
            }
        }
    }
}

@Composable
private fun TabPill(label: String, detail: String, selected: Boolean, modifier: Modifier, onClick: () -> Unit) {
    val color = if (selected) OnSand else MaterialTheme.colorScheme.onSurfaceVariant
    Column(
        modifier
            .clip(RoundedCornerShape(18.dp))
            .background(if (selected) Sand else androidx.compose.ui.graphics.Color.Transparent)
            .clickable(role = Role.Tab, onClick = onClick)
            .padding(horizontal = 4.dp, vertical = 8.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        // vier Reiter nebeneinander: die Schrift wird bei Bedarf kleiner, statt abzuschneiden
        BasicText(
            label, maxLines = 1, softWrap = false,
            style = TextStyle(color = color, fontWeight = if (selected) FontWeight.Medium else FontWeight.Normal, textAlign = TextAlign.Center),
            autoSize = TextAutoSize.StepBased(minFontSize = 9.sp, maxFontSize = 14.sp, stepSize = 0.5.sp),
        )
        // zweite Zeile immer da, damit alle Reiter gleich hoch sind
        BasicText(
            detail.ifEmpty { " " }, maxLines = 1, softWrap = false,
            style = TextStyle(color = color.copy(alpha = 0.8f), textAlign = TextAlign.Center),
            autoSize = TextAutoSize.StepBased(minFontSize = 8.sp, maxFontSize = 11.sp, stepSize = 0.5.sp),
        )
    }
}
