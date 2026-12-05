package io.github.haigerman.familylist.ui

import android.graphics.Bitmap
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.asPaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Snackbar
import androidx.compose.material3.SnackbarDuration
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.SnackbarResult
import androidx.compose.material3.SwipeToDismissBox
import androidx.compose.material3.SwipeToDismissBoxValue
import androidx.compose.material3.rememberSwipeToDismissBoxState
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import io.github.haigerman.familylist.data.Attachment
import io.github.haigerman.familylist.data.Attachments
import io.github.haigerman.familylist.data.FamilyData
import io.github.haigerman.familylist.data.Note
import io.github.haigerman.familylist.data.NoteDelete
import io.github.haigerman.familylist.data.NotePut
import io.github.haigerman.familylist.data.Settings
import io.github.haigerman.familylist.data.Store
import io.github.haigerman.familylist.data.attachmentFolders
import io.github.haigerman.familylist.data.newId
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import java.time.LocalDateTime
import java.time.format.DateTimeFormatter
import java.util.Locale

/** Die eigenen Notizen, die neueste zuerst. */
fun myNotes(data: FamilyData, myName: String): List<Note> =
    data.notes.filter { it.visibleFor(myName) }.sortedByDescending { it.created ?: LocalDateTime.MIN }

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun NotesTab(data: FamilyData, myName: String) {
    val scope = rememberCoroutineScope()
    // geöffnete Notiz: vorhandene (Ansicht) oder neue (gleich im Bearbeiten)
    var open by remember { mutableStateOf<Note?>(null) }
    var creating by remember { mutableStateOf(false) }
    var refreshing by remember { mutableStateOf(false) }
    // weggewischt, aber noch nicht gelöscht: so lange „Rückgängig“ angeboten wird
    var hidden by remember { mutableStateOf(setOf<String>()) }
    val snackbar = remember { SnackbarHostState() }
    val notes = myNotes(data, myName).filter { it.id !in hidden }

    /**
     * Nach links gewischt: erst ausblenden und „Rückgängig“ anbieten, gelöscht wird erst danach –
     * samt Anhängen. Verlässt man den Bildschirm vorher, wird trotzdem gelöscht.
     */
    fun swipedAway(note: Note) {
        hidden = hidden + note.id
        scope.launch {
            var undone = false
            try {
                undone = snackbar.showSnackbar(
                    "„${note.title}“ gelöscht", actionLabel = "Rückgängig", duration = SnackbarDuration.Short,
                ) == SnackbarResult.ActionPerformed
            } finally {
                if (!undone) Store.submit(NoteDelete(listOf(note.id)))
                hidden = hidden - note.id
            }
        }
    }

    Box(Modifier.fillMaxSize()) {
    Column(Modifier.fillMaxSize()) {
        Row(Modifier.padding(horizontal = 16.dp, vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(
                "Meine Notizen", fontSize = 15.sp, color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.weight(1f).padding(start = 8.dp),
            )
            PrimaryButton("＋ Notiz", enabled = myName.isNotBlank()) { creating = true }
        }

        PullToRefreshBox(
            isRefreshing = refreshing,
            onRefresh = {
                refreshing = true
                scope.launch { Store.sync(); refreshing = false }
            },
            modifier = Modifier.weight(1f),
        ) {
            val bottom = WindowInsets.navigationBars.asPaddingValues().calculateBottomPadding()
            LazyColumn(
                Modifier.fillMaxSize(),
                contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 8.dp, bottom = bottom + 24.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                if (myName.isBlank()) {
                    item(key = "name") {
                        Text(
                            "Lege in den Einstellungen deinen Namen fest – Notizen sieht in der App nur, wer sie angelegt hat.",
                            fontSize = 14.sp, color = Coral, textAlign = TextAlign.Center,
                            modifier = Modifier.fillMaxWidth().padding(horizontal = 24.dp, vertical = 36.dp),
                        )
                    }
                } else if (notes.isEmpty()) {
                    item(key = "empty") {
                        Text(
                            "Noch keine Notizen.\nMit „Notiz“ legst du eine an – auf Wunsch mit Anhängen wie PDFs oder Fotos.",
                            fontSize = 14.sp, color = MaterialTheme.colorScheme.onSurfaceVariant, textAlign = TextAlign.Center,
                            modifier = Modifier.fillMaxWidth().padding(horizontal = 24.dp, vertical = 36.dp),
                        )
                    }
                }
                items(notes, key = { it.id }) { note ->
                    SwipeToDelete(Modifier.animateItem(), onDelete = { swipedAway(note) }) {
                        NoteCard(note, Modifier) { open = note }
                    }
                }
                if (myName.isNotBlank()) {
                    item(key = "hint") {
                        Text(
                            (if (notes.isNotEmpty()) "Zum Löschen eine Notiz nach links wischen. " else "") +
                                "🔒 Deine Notizen siehst in der App nur du. In OpenCloud liegen sie in Notizen.md – dort kann sie jeder im Space lesen.",
                            fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant,
                            modifier = Modifier.padding(start = 8.dp, top = 8.dp),
                        )
                    }
                }
            }
        }
    }

    SnackbarHost(
        snackbar, Modifier.align(Alignment.BottomCenter).navigationBarsPadding().padding(16.dp),
    ) { data ->
        Snackbar(data, containerColor = CardOn, contentColor = MaterialTheme.colorScheme.onSurface, actionColor = Sand)
    }
    }

    if (creating || open != null) {
        // die Notiz aktuell halten: kommt beim Abgleich etwas dazu (z. B. ein Anhang), zeigt die Ansicht es
        val current = open?.let { o -> data.notes.firstOrNull { it.id == o.id } ?: o }
        NoteScreen(current, myName, onClose = { creating = false; open = null })
    }
}

/** Nach links wischen löscht; dahinter erscheint ein roter Streifen mit „Löschen“. */
@Composable
private fun SwipeToDelete(modifier: Modifier, onDelete: () -> Unit, content: @Composable () -> Unit) {
    val state = rememberSwipeToDismissBoxState()
    SwipeToDismissBox(
        state = state,
        modifier = modifier,
        enableDismissFromStartToEnd = false,
        enableDismissFromEndToStart = true,
        onDismiss = { if (it == SwipeToDismissBoxValue.EndToStart) onDelete() },
        backgroundContent = {
            val active = state.targetValue == SwipeToDismissBoxValue.EndToStart
            Box(
                Modifier
                    .fillMaxSize()
                    .clip(RoundedCornerShape(20.dp))
                    .background(Coral.copy(alpha = if (active) 0.85f else 0.35f))
                    .padding(horizontal = 24.dp),
                contentAlignment = Alignment.CenterEnd,
            ) {
                Text("🗑  Löschen", fontSize = 15.sp, fontWeight = FontWeight.Medium, color = Night)
            }
        },
    ) { content() }
}

@Composable
private fun NoteCard(note: Note, modifier: Modifier, onClick: () -> Unit) {
    Column(
        modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(20.dp))
            .background(Card)
            .border(1.dp, TileEdge, RoundedCornerShape(20.dp))
            .clickable(onClick = onClick)
            .padding(horizontal = 16.dp, vertical = 12.dp),
    ) {
        Text(note.title, fontSize = 17.sp, color = MaterialTheme.colorScheme.onSurface, maxLines = 2, overflow = TextOverflow.Ellipsis)
        val preview = plainPreview(note.text)
        if (preview.isNotEmpty()) {
            Text(
                preview, fontSize = 14.sp, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 3, overflow = TextOverflow.Ellipsis,
                modifier = Modifier.padding(top = 4.dp),
            )
        }
        val footer = listOfNotNull(
            note.created?.let { noteDate(it) },
            note.attachments.takeIf { it.isNotEmpty() }?.let { "📎 ${it.size}" },
        ).joinToString("  ·  ")
        if (footer.isNotEmpty()) {
            Text(footer, fontSize = 12.sp, color = Mist, modifier = Modifier.padding(top = 6.dp))
        }
    }
}

/** „1. Dez., 10:15“ – mit Jahr, wenn es nicht das laufende ist. */
fun noteDate(t: LocalDateTime): String =
    t.format(DateTimeFormatter.ofPattern(if (t.year == LocalDateTime.now().year) "d. MMM, HH:mm" else "d. MMM yyyy, HH:mm", Locale.GERMAN))

/** Text ohne Markdown-Zeichen für die Vorschau in der Liste. */
fun plainPreview(text: String): String =
    text.lines().map { l ->
        l.trim().replace(Regex("^#{1,6}\\s+"), "").replace(Regex("^([-*+]|\\d+\\.)\\s+(\\[[ xX]]\\s+)?"), "• ")
            .replace(Regex("^>\\s?"), "").replace(Regex("\\*\\*|__|`"), "").replace(Regex("\\[(.+?)]\\((.+?)\\)"), "$1")
    }.filter { it.isNotEmpty() && it != "---" }.joinToString("\n")

/**
 * Eine Notiz als ganzer Bildschirm. Vorhandene Notizen öffnen zum Lesen (Markdown wird
 * dargestellt), „Bearbeiten“ wechselt in die Eingabe. Neue Notizen öffnen gleich zum Bearbeiten.
 */
@Composable
private fun NoteScreen(note: Note?, myName: String, onClose: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val id = remember { note?.id ?: newId() }
    var editing by remember { mutableStateOf(note == null) }
    var title by remember { mutableStateOf(note?.title.orEmpty()) }
    var text by remember { mutableStateOf(note?.text.orEmpty()) }
    val files = remember { mutableStateListOf<Attachment>().apply { note?.attachments?.let(::addAll) } }
    /** In dieser Sitzung hochgeladen – wird verworfen, wenn nicht gespeichert wird. */
    val uploaded = remember { mutableStateListOf<String>() }
    /** Anhang-Ordner der Notiz: der bisherige, sonst beim ersten Hochladen ein neuer mit Datum und Titel. */
    var folder by remember { mutableStateOf(note?.attachmentFolders()?.minOrNull()) }
    var newFolder by remember { mutableStateOf<String?>(null) }
    val folderLock = remember { Mutex() }
    var uploading by remember { mutableStateOf(0) }
    var error by remember { mutableStateOf<String?>(null) }
    var confirmDelete by remember { mutableStateOf(false) }
    var confirmDiscard by remember { mutableStateOf(false) }

    // beim Lesen den Stand aus dem Abgleich übernehmen (z. B. ergänzt über den Chat)
    LaunchedEffect(note, editing) {
        if (!editing && note != null) {
            title = note.title
            text = note.text
            files.clear(); files.addAll(note.attachments)
        }
    }

    val changed = note == null && (title.isNotBlank() || text.isNotBlank() || files.isNotEmpty()) ||
        note != null && (title != note.title || text != note.text || files.toList() != note.attachments)

    fun discard() {
        Store.trash(uploaded.toList() + listOfNotNull(newFolder))
        onClose()
    }

    fun save() {
        val cleanTitle = title.trim().ifEmpty { text.lineSequence().map { it.trim().trimStart('#', ' ') }.firstOrNull { it.isNotEmpty() }?.take(60) ?: "Notiz" }
        val result = Note(
            id = id, title = cleanTitle, text = text.trimEnd(), by = note?.by?.ifBlank { null } ?: myName,
            created = note?.created ?: LocalDateTime.now().withSecond(0).withNano(0), attachments = files.toList(),
        )
        if (result != note) Store.submit(NotePut(result))
        // entfernte Anhänge im Space löschen
        val kept = files.map { it.path }.toSet()
        Store.trash((note?.attachments.orEmpty().map { it.path } + uploaded).filter { it !in kept })
        uploaded.clear()
        if (note == null) onClose() else editing = false
    }

    fun close() {
        when {
            uploading > 0 -> error = "Bitte warten, bis der Anhang hochgeladen ist."
            editing && changed -> confirmDiscard = true
            editing && note != null -> editing = false
            else -> onClose()
        }
    }

    val pick = rememberLauncherForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { uris ->
        for (uri in uris) {
            uploading++
            error = null
            scope.launch {
                try {
                    // mehrere Dateien auf einmal: nur die erste legt den Ordner an, die anderen warten darauf
                    val target = folderLock.withLock {
                        folder ?: Attachments.newFolder(
                            title.trim().ifEmpty { text.lineSequence().map { it.trim().trimStart('#', ' ') }.firstOrNull { it.isNotEmpty() } ?: "Notiz" },
                            note?.created ?: LocalDateTime.now(),
                        ).also { folder = it; newFolder = it }
                    }
                    val a = Attachments.upload(context, target, uri)
                    files += a
                    uploaded += a.path
                } catch (e: Exception) {
                    error = e.message ?: "Hochladen fehlgeschlagen."
                } finally {
                    uploading--
                }
            }
        }
    }

    Dialog(onDismissRequest = { close() }, properties = DialogProperties(usePlatformDefaultWidth = false, decorFitsSystemWindows = false)) {
        BackHandler { close() }
        Backdrop {
            Column(Modifier.fillMaxSize().imePadding()) {
                Row(Modifier.statusBarsPadding().padding(start = 8.dp, end = 12.dp, top = 12.dp), verticalAlignment = Alignment.CenterVertically) {
                    SymbolButton("‹", if (editing) "Abbrechen" else "Zurück") { close() }
                    Text(
                        if (note == null) "Neue Notiz" else if (editing) "Notiz bearbeiten" else "Notiz",
                        fontSize = 20.sp, color = MaterialTheme.colorScheme.onSurface, modifier = Modifier.weight(1f),
                    )
                    if (editing) {
                        PrimaryButton("Speichern", enabled = (title.isNotBlank() || text.isNotBlank()) && uploading == 0) { save() }
                    } else {
                        OutlineButton("✎ Bearbeiten") { editing = true }
                    }
                }
                Column(
                    Modifier
                        .weight(1f)
                        .verticalScroll(rememberScrollState())
                        .navigationBarsPadding()
                        .padding(horizontal = 20.dp, vertical = 12.dp),
                ) {
                    if (editing) {
                        OutlinedTextField(
                            value = title, onValueChange = { title = it.replace("\n", " ") }, label = { Text("Titel") }, singleLine = true,
                            keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences),
                            colors = fieldColors(), modifier = Modifier.fillMaxWidth(),
                        )
                        Spacer(Modifier.height(10.dp))
                        OutlinedTextField(
                            value = text, onValueChange = { text = it }, label = { Text("Notiz") },
                            keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences),
                            colors = fieldColors(), modifier = Modifier.fillMaxWidth().heightIn(min = 220.dp),
                        )
                        Text(
                            "Markdown geht: **fett**, *kursiv*, „- “ für Listen, „# “ für Überschriften.",
                            fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(start = 4.dp, top = 6.dp),
                        )
                    } else {
                        Text(title, fontSize = 24.sp, fontWeight = FontWeight.Light, color = MaterialTheme.colorScheme.onSurface)
                        note?.created?.let {
                            Text(noteDate(it), fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 2.dp))
                        }
                        Spacer(Modifier.height(14.dp))
                        if (text.isNotBlank()) SelectionContainer { MarkdownText(text) }
                    }

                    if (files.isNotEmpty() || editing) {
                        SectionLabel("Anhänge", Modifier.padding(top = 8.dp))
                    }
                    for (a in files.toList()) {
                        AttachmentView(a, editing, onRemove = { files.remove(a) }, onError = { error = it })
                        Spacer(Modifier.height(8.dp))
                    }
                    if (uploading > 0) {
                        Text("⏳ Wird hochgeladen …", fontSize = 14.sp, color = Mist, modifier = Modifier.padding(start = 8.dp, bottom = 8.dp))
                    }
                    if (editing) {
                        OutlineButton("📎 Anhang hinzufügen", Modifier.fillMaxWidth()) { pick.launch(arrayOf("*/*")) }
                    }
                    error?.let { Text(it, fontSize = 14.sp, color = Coral, modifier = Modifier.padding(top = 10.dp)) }

                    if (editing && note != null) {
                        Spacer(Modifier.height(28.dp))
                        TextButton(onClick = { confirmDelete = true }) { Text("Notiz löschen", color = Coral) }
                    }
                    Spacer(Modifier.height(24.dp))
                }
            }
        }
    }

    if (confirmDelete && note != null) {
        AlertDialog(
            onDismissRequest = { confirmDelete = false },
            containerColor = Card,
            title = { Text("Notiz löschen?") },
            text = { Text(if (note.attachments.isEmpty()) "„${note.title}“ wird gelöscht." else "„${note.title}“ wird samt Anhängen gelöscht.") },
            confirmButton = {
                TextButton(onClick = {
                    Store.submit(NoteDelete(listOf(note.id)))
                    Store.trash(uploaded.toList())
                    confirmDelete = false
                    onClose()
                }) { Text("Löschen", color = Coral) }
            },
            dismissButton = { TextButton(onClick = { confirmDelete = false }) { Text("Abbrechen", color = MaterialTheme.colorScheme.onSurfaceVariant) } },
        )
    }
    if (confirmDiscard) {
        AlertDialog(
            onDismissRequest = { confirmDiscard = false },
            containerColor = Card,
            title = { Text("Änderungen verwerfen?") },
            confirmButton = {
                TextButton(onClick = {
                    confirmDiscard = false
                    if (note == null) discard() else {
                        Store.trash(uploaded.toList())
                        uploaded.clear()
                        title = note.title; text = note.text
                        files.clear(); files.addAll(note.attachments)
                        editing = false
                    }
                }) { Text("Verwerfen", color = Coral) }
            },
            dismissButton = { TextButton(onClick = { confirmDiscard = false }) { Text("Weiter bearbeiten", color = Sand) } },
        )
    }
}

/** Ein Anhang: Bilder mit Vorschau, andere Dateien als Zeile. Antippen öffnet die Datei. */
@Composable
private fun AttachmentView(a: Attachment, editing: Boolean, onRemove: () -> Unit, onError: (String) -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var busy by remember { mutableStateOf(false) }
    var sharing by remember { mutableStateOf(false) }
    var preview by remember(a.path) { mutableStateOf<Bitmap?>(null) }
    if (a.isImage) {
        LaunchedEffect(a.path) {
            preview = runCatching { Attachments.thumbnail(Attachments.fetch(context, a)) }.getOrNull()
        }
    }
    fun open() {
        if (busy) return
        busy = true
        scope.launch {
            try {
                val file = Attachments.fetch(context, a)
                if (!Attachments.open(context, a, file)) onError("Keine App zum Öffnen von „${a.name}“ gefunden.")
            } catch (e: Exception) {
                onError(e.message ?: "Öffnen fehlgeschlagen.")
            } finally {
                busy = false
            }
        }
    }
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(Card).border(1.dp, TileEdge, RoundedCornerShape(16.dp)).clickable { open() }) {
        preview?.let { bmp ->
            Image(
                bmp.asImageBitmap(), a.name, contentScale = ContentScale.Crop,
                modifier = Modifier.fillMaxWidth().heightIn(max = 260.dp).height((bmp.height * 1f / bmp.width * 320).coerceIn(120f, 260f).dp),
            )
        }
        Row(Modifier.padding(start = 14.dp, end = 4.dp, top = 6.dp, bottom = 6.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(
                when {
                    a.isPdf -> "📄"
                    a.isImage -> "🖼"
                    else -> "📎"
                },
                fontSize = 20.sp,
            )
            Spacer(Modifier.width(10.dp))
            Text(a.name, fontSize = 15.sp, color = MaterialTheme.colorScheme.onSurface, maxLines = 2, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
            if (busy) Text("⏳", fontSize = 16.sp, modifier = Modifier.padding(horizontal = 12.dp))
            SymbolButton("✉", "Per Mail einladen", color = Mist) { sharing = true }
            if (editing) SymbolButton("✕", "Anhang entfernen", onClick = onRemove)
        }
    }
    if (sharing) InviteDialog(a) { sharing = false }
}

/**
 * Per Mail einladen („Guest Feature“ ab OpenCloud 9): OpenCloud schickt der Person eine Mail mit
 * einem persönlichen Link zur Datei. Sie braucht kein Konto und öffnet die Datei im Browser.
 */
@Composable
private fun InviteDialog(a: Attachment, onDismiss: () -> Unit) {
    val scope = rememberCoroutineScope()
    var setup by remember { mutableStateOf<Attachments.InviteSetup?>(null) }
    var role by remember { mutableStateOf<String?>(null) }
    var emails by remember { mutableStateOf("") }
    var days by remember { mutableStateOf(0) }
    var busy by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf<String?>(null) }
    var done by remember { mutableStateOf<List<String>>(emptyList()) }

    LaunchedEffect(a.path) {
        try {
            val s = Attachments.inviteSetup(a)
            setup = s
            role = s.roles.firstOrNull()?.id
        } catch (e: Exception) {
            error = e.message ?: "OpenCloud nicht erreichbar."
        } finally {
            busy = false
        }
    }
    val list = Attachments.parseEmails(emails)
    val invalid = list.filterNot(Attachments::isEmail)
    val disabled = setup?.guestsEnabled == false

    AlertDialog(
        onDismissRequest = { if (!busy) onDismiss() },
        containerColor = Card,
        title = { Text("Per Mail einladen") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text(
                    "OpenCloud schickt eine Mail mit einem persönlichen Link zu „${a.name}“. Wer eingeladen wird, braucht kein Konto.",
                    fontSize = 14.sp, color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                val s = setup
                when {
                    s == null && busy -> Text("⏳ Frage OpenCloud …", fontSize = 14.sp, color = Mist)
                    disabled -> Text(
                        "Einladungen per Mail sind in deiner OpenCloud ausgeschaltet. Der Admin schaltet sie mit " +
                            "OC_ENABLE_GUEST_LINKS=true ein (ab OpenCloud 9, braucht einen Mailversand).",
                        fontSize = 14.sp, color = Coral,
                    )
                    s != null && done.isEmpty() -> {
                        OutlinedTextField(
                            value = emails, onValueChange = { emails = it; error = null },
                            label = { Text("E-Mail-Adresse") }, placeholder = { Text("name@example.org") },
                            supportingText = { if (invalid.isNotEmpty()) Text("Keine gültige Adresse: ${invalid.joinToString()}", color = Coral) else Text("Mehrere mit Komma trennen") },
                            keyboardOptions = KeyboardOptions(keyboardType = androidx.compose.ui.text.input.KeyboardType.Email, autoCorrectEnabled = false),
                            colors = fieldColors(), modifier = Modifier.fillMaxWidth(),
                        )
                        if (s.roles.size > 1) {
                            Text("Darf", fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                            androidx.compose.foundation.layout.FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                                for (r in s.roles) TagChip(r.name, 0x8CC7C4, selected = role == r.id, large = true) { role = r.id }
                            }
                            s.roles.firstOrNull { it.id == role }?.description?.takeIf { it.isNotBlank() }?.let {
                                Text(it, fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                            }
                        }
                        Text("Zugang", fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            for ((d, label) in listOf(0 to "unbegrenzt", 7 to "7 Tage", 30 to "30 Tage")) {
                                TagChip(label, 0xE8C77A, selected = days == d, large = true) { days = d }
                            }
                        }
                    }
                }
                if (done.isNotEmpty()) {
                    Text("✓ Eingeladen: ${done.joinToString()}", fontSize = 15.sp, color = Mist)
                    Text("OpenCloud schickt die Einladung per Mail.", fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                if (busy && setup != null) Text("⏳ Lade ein …", fontSize = 14.sp, color = Mist)
                error?.let { Text(it, fontSize = 14.sp, color = Coral) }
            }
        },
        confirmButton = {
            val s = setup
            val r = role
            if (s != null && !disabled && done.isEmpty()) {
                TextButton(enabled = !busy && r != null && list.isNotEmpty() && invalid.isEmpty(), onClick = {
                    busy = true
                    error = null
                    scope.launch {
                        val ok = ArrayList<String>()
                        for (email in list) {
                            try {
                                Attachments.invite(s.itemId, email, r!!, days)
                                ok += email
                            } catch (e: Exception) {
                                error = "$email: " + (e.message ?: "Einladung fehlgeschlagen.")
                                break
                            }
                        }
                        done = ok
                        emails = list.filterNot { it in ok }.joinToString(", ")
                        busy = false
                    }
                }) { Text("Einladen", color = Sand) }
            }
        },
        dismissButton = {
            TextButton(enabled = !busy || setup == null, onClick = onDismiss) {
                Text(if (done.isNotEmpty()) "Fertig" else "Schließen", color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        },
    )
}

/**
 * Einfache Markdown-Darstellung für Notizen: Überschriften, Listen, Aufgaben-Kästchen, Zitate,
 * Trennlinien sowie **fett**, *kursiv*, `Code` und Links. Tabellen erscheinen als Text.
 */
@Composable
fun MarkdownText(text: String) {
    val color = MaterialTheme.colorScheme.onSurface
    val soft = MaterialTheme.colorScheme.onSurfaceVariant
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        var inCode = false
        for (raw in text.lines()) {
            val line = raw.trimEnd()
            if (line.trim().startsWith("```")) {
                inCode = !inCode
                continue
            }
            if (inCode) {
                Text(line, fontSize = 14.sp, fontFamily = FontFamily.Monospace, color = soft)
                continue
            }
            val heading = Regex("^(#{1,6})\\s+(.*)$").matchEntire(line)
            val bullet = Regex("^(\\s*)[-*+]\\s+(?:\\[([ xX])]\\s+)?(.*)$").matchEntire(line)
            val numbered = Regex("^(\\s*)(\\d+)[.)]\\s+(.*)$").matchEntire(line)
            when {
                line.isBlank() -> Spacer(Modifier.height(6.dp))
                heading != null -> {
                    val level = heading.groupValues[1].length
                    Text(
                        inline(heading.groupValues[2]), fontSize = when (level) { 1 -> 21.sp; 2 -> 19.sp; else -> 17.sp },
                        fontWeight = FontWeight.SemiBold, color = color, modifier = Modifier.padding(top = 8.dp),
                    )
                }
                Regex("^\\s*(?:(?:-\\s*){3,}|(?:\\*\\s*){3,}|(?:_\\s*){3,})$").matches(line) -> HorizontalDivider(Modifier.padding(vertical = 6.dp), color = soft.copy(alpha = 0.3f))
                bullet != null -> {
                    val indent = (bullet.groupValues[1].length / 2).coerceAtMost(4)
                    val box = bullet.groupValues[2]
                    val mark = when {
                        box.isEmpty() -> "•"
                        box.equals("x", true) -> "☑"
                        else -> "☐"
                    }
                    ListLine(mark, inline(bullet.groupValues[3]), indent, color, done = box.equals("x", true))
                }
                numbered != null -> ListLine(numbered.groupValues[2] + ".", inline(numbered.groupValues[3]), (numbered.groupValues[1].length / 2).coerceAtMost(4), color)
                line.startsWith(">") -> Text(
                    inline(line.removePrefix(">").trim()), fontSize = 15.sp, fontStyle = FontStyle.Italic, color = soft,
                    modifier = Modifier.padding(start = 10.dp),
                )
                else -> Text(inline(line), fontSize = 15.sp, color = color, lineHeight = 21.sp)
            }
        }
    }
}

@Composable
private fun ListLine(mark: String, content: AnnotatedString, indent: Int, color: androidx.compose.ui.graphics.Color, done: Boolean = false) {
    Row(Modifier.padding(start = (indent * 16).dp)) {
        Text(mark, fontSize = 15.sp, color = Sand, modifier = Modifier.width(26.dp))
        Text(
            content, fontSize = 15.sp, lineHeight = 21.sp, color = if (done) color.copy(alpha = 0.55f) else color,
            textDecoration = if (done) TextDecoration.LineThrough else null,
        )
    }
}

/** **fett**, *kursiv* / _kursiv_, `Code`, [Text](Link) */
fun inline(text: String): AnnotatedString = buildAnnotatedString {
    val token = Regex("\\*\\*(.+?)\\*\\*|__(.+?)__|(?<![\\w*])\\*(?!\\s)(.+?)(?<!\\s)\\*(?![\\w*])|(?<![\\w_])_(?!\\s)(.+?)(?<!\\s)_(?![\\w_])|`(.+?)`|\\[(.+?)]\\((.+?)\\)")
    var pos = 0
    for (m in token.findAll(text)) {
        append(text.substring(pos, m.range.first))
        val g = m.groupValues
        when {
            g[1].isNotEmpty() || g[2].isNotEmpty() -> withStyle(SpanStyle(fontWeight = FontWeight.Bold)) { append(g[1].ifEmpty { g[2] }) }
            g[3].isNotEmpty() || g[4].isNotEmpty() -> withStyle(SpanStyle(fontStyle = FontStyle.Italic)) { append(g[3].ifEmpty { g[4] }) }
            g[5].isNotEmpty() -> withStyle(SpanStyle(fontFamily = FontFamily.Monospace, background = CardOn)) { append(g[5]) }
            else -> withStyle(SpanStyle(color = Mist, textDecoration = TextDecoration.Underline)) { append(g[6]) }
        }
        pos = m.range.last + 1
    }
    append(text.substring(pos))
}
