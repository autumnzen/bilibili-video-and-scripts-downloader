package io.github.autumnzen.bilidownloader

import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.runtime.LaunchedEffect
import androidx.lifecycle.viewmodel.compose.viewModel
import io.github.autumnzen.bilidownloader.ui.AppRoot
import io.github.autumnzen.bilidownloader.ui.AppViewModel
import io.github.autumnzen.bilidownloader.ui.theme.BiliDownloaderTheme

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        val shared = intent.takeIf { it.action == Intent.ACTION_SEND }?.getStringExtra(Intent.EXTRA_TEXT)
        setContent {
            BiliDownloaderTheme {
                val model: AppViewModel = viewModel()
                LaunchedEffect(shared) { shared?.let(model::setInput) }
                AppRoot(model)
            }
        }
    }
}
