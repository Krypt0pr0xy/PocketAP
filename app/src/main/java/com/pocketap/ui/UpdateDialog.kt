package com.pocketap.ui

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import com.pocketap.update.Updater
import kotlinx.coroutines.launch

private sealed interface UpState {
    data object Idle : UpState
    data object Checking : UpState
    data object Current : UpState
    data class Found(val r: Updater.Release) : UpState
    data class Loading(val p: Float) : UpState
    data class Failed(val msg: String) : UpState
}

/**
 * Update check for self-updating test builds (see [Updater]). [auto]: silent check at app start,
 * a dialog appears only when a newer version is on the server. Otherwise a button for the settings.
 * Shows nothing at all in store and F-Droid builds.
 */
@Composable
fun UpdateCheck(auto: Boolean) {
    val ctx = LocalContext.current
    if (!remember { Updater.enabled(ctx) }) return
    val scope = rememberCoroutineScope()
    var st by remember { mutableStateOf<UpState>(UpState.Idle) }
    val check: () -> Unit = {
        st = UpState.Checking
        scope.launch {
            st = runCatching { Updater.check(ctx) }.fold(
                { r -> if (r != null) UpState.Found(r) else if (auto) UpState.Idle else UpState.Current },
                { e -> if (auto) UpState.Idle else UpState.Failed(e.message ?: e.toString()) },
            )
        }
    }
    if (auto) LaunchedEffect(Unit) { check() }
    else OutlinedButton(onClick = check, enabled = st !is UpState.Checking && st !is UpState.Loading) {
        Text(if (st is UpState.Checking) "Suche Update …" else "Nach Updates suchen")
    }

    val close = { st = UpState.Idle }
    when (val s = st) {
        is UpState.Found -> AlertDialog(
            onDismissRequest = close,
            title = { Text("Update verfügbar") },
            text = { Text("Version " + (s.r.versionName + if (s.r.commit.isNotEmpty()) " (${s.r.commit})" else "") + " ist verfügbar.") },
            confirmButton = {
                TextButton(onClick = {
                    st = UpState.Loading(0f)
                    scope.launch {
                        runCatching { Updater.download(ctx, s.r) { p -> st = UpState.Loading(p) } }
                            .onSuccess { f -> close(); runCatching { Updater.install(ctx, f) }.onFailure { e -> st = UpState.Failed(e.message ?: e.toString()) } }
                            .onFailure { e -> st = UpState.Failed(e.message ?: e.toString()) }
                    }
                }) { Text("Installieren") }
            },
            dismissButton = { TextButton(onClick = close) { Text("Später") } },
        )
        is UpState.Loading -> AlertDialog(
            onDismissRequest = {},
            title = { Text("Update wird geladen") },
            text = {
                Column {
                    LinearProgressIndicator(progress = { s.p }, modifier = Modifier.fillMaxWidth())
                    Spacer(Modifier.height(8.dp))
                    Text("${(s.p * 100).toInt()} %", color = TextDim)
                }
            },
            confirmButton = {},
        )
        is UpState.Current -> AlertDialog(
            onDismissRequest = close,
            title = { Text("Kein Update") },
            text = { Text("Die installierte Version ist aktuell.") },
            confirmButton = { TextButton(onClick = close) { Text("OK") } },
        )
        is UpState.Failed -> AlertDialog(
            onDismissRequest = close,
            title = { Text("Update fehlgeschlagen") },
            text = { Text(s.msg) },
            confirmButton = { TextButton(onClick = close) { Text("OK") } },
        )
        else -> {}
    }
}
