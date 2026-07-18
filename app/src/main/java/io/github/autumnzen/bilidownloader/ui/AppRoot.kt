@file:Suppress("SetJavaScriptEnabled")

package io.github.autumnzen.bilidownloader.ui

import android.content.Intent
import android.content.Context
import android.graphics.Bitmap
import android.net.Uri
import android.provider.MediaStore
import android.util.Log
import android.webkit.CookieManager
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateContentSize
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.togetherWith
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.tween
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.Spring
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.Logout
import androidx.compose.material.icons.automirrored.outlined.PlaylistPlay
import androidx.compose.material.icons.automirrored.outlined.DriveFileMove
import androidx.compose.material.icons.automirrored.outlined.Login
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.compose.ui.viewinterop.AndroidView
import coil3.compose.AsyncImage
import coil3.network.NetworkHeaders
import coil3.network.httpHeaders
import coil3.request.ImageRequest
import com.google.zxing.BarcodeFormat
import com.google.zxing.qrcode.QRCodeWriter
import io.github.autumnzen.bilidownloader.domain.model.*
import io.github.autumnzen.bilidownloader.data.database.DownloadResultEntity
import io.github.autumnzen.bilidownloader.security.BilibiliWebSession
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

private enum class Destination(val label: String) { DOWNLOAD("新建"), TASKS("任务"), FILES("文件"), PROFILE("我的") }
private val PagePadding = 18.dp
private val SectionRadius = 20.dp

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AppRoot(model: AppViewModel) {
    val state by model.state.collectAsState()
    var destination by remember { mutableStateOf(Destination.DOWNLOAD) }
    Scaffold(
        containerColor = MaterialTheme.colorScheme.background,
        topBar = { AppHeader() },
        bottomBar = { AppNavigation(destination) { destination = it } },
    ) { padding ->
        AnimatedContent(
            destination,
            transitionSpec = {
                val forward = targetState.ordinal >= initialState.ordinal
                (slideInHorizontally { if (forward) it / 7 else -it / 7 } + fadeIn()) togetherWith
                    (slideOutHorizontally { if (forward) -it / 10 else it / 10 } + fadeOut())
            },
            label = "destination",
            modifier = Modifier.padding(padding),
        ) { page ->
            when (page) {
                Destination.DOWNLOAD -> DownloadScreen(state, model)
                Destination.TASKS -> TaskScreen(state.progress, model)
                Destination.FILES -> FilesScreen(state.files, model)
                Destination.PROFILE -> ProfilePage(state, model)
            }
        }
    }
    state.message?.let { message ->
        AlertDialog(
            onDismissRequest = model::clearMessage,
            icon = { Icon(Icons.Outlined.Info, null) },
            title = { Text("状态提示") }, text = { Text(message) },
            confirmButton = { TextButton(onClick = model::clearMessage) { Text("知道了") } },
        )
    }
    if (state.loginCenterOpen) LoginCenter(state, model)
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun AppHeader() {
    TopAppBar(
        title = {
            Column {
                Text("Bilibili Downloader", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                Text("视频与台本下载", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        },
        colors = TopAppBarDefaults.topAppBarColors(containerColor = MaterialTheme.colorScheme.surface),
    )
}

@Composable
private fun AppNavigation(selected: Destination, onSelect: (Destination) -> Unit) {
    Box(
        Modifier.fillMaxWidth().background(MaterialTheme.colorScheme.background)
            .windowInsetsPadding(WindowInsets.navigationBars).padding(horizontal = 16.dp, vertical = 8.dp),
    ) {
        Surface(
            modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(28.dp),
            color = MaterialTheme.colorScheme.surface.copy(alpha = 0.98f),
            border = androidx.compose.foundation.BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.7f)),
            shadowElevation = 8.dp,
        ) {
            BoxWithConstraints(Modifier.fillMaxWidth().height(66.dp).padding(6.dp)) {
                val itemWidth = maxWidth / Destination.entries.size
                val selectedOffset by animateDpAsState(
                    targetValue = itemWidth * selected.ordinal,
                    animationSpec = spring(dampingRatio = 0.82f, stiffness = Spring.StiffnessLow),
                    label = "nav-pill-offset",
                )
                Surface(
                    modifier = Modifier.align(Alignment.CenterStart).offset(x = selectedOffset).width(itemWidth).height(54.dp),
                    shape = RoundedCornerShape(22.dp), color = MaterialTheme.colorScheme.primaryContainer,
                ) {}
                Row(Modifier.fillMaxSize(), verticalAlignment = Alignment.CenterVertically) {
                Destination.entries.forEach { item ->
                    val icon = when (item) {
                        Destination.DOWNLOAD -> Icons.Outlined.AddCircleOutline
                        Destination.TASKS -> Icons.Outlined.Downloading
                        Destination.FILES -> Icons.Outlined.FolderOpen
                        Destination.PROFILE -> Icons.Outlined.PersonOutline
                    }
                    val isSelected = selected == item
                    val iconScale by animateFloatAsState(
                        if (isSelected) 1.08f else 0.94f,
                        animationSpec = spring(dampingRatio = 0.76f, stiffness = Spring.StiffnessMediumLow),
                        label = "nav-icon-scale",
                    )
                    Surface(
                        onClick = { onSelect(item) }, modifier = Modifier.weight(1f),
                        shape = RoundedCornerShape(22.dp), color = Color.Transparent,
                    ) {
                        Column(Modifier.fillMaxWidth().padding(vertical = 7.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                            Icon(icon, item.label, Modifier.size(22.dp).graphicsLayer { scaleX = iconScale; scaleY = iconScale }, tint = if (isSelected) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant)
                            Spacer(Modifier.height(3.dp))
                            Text(item.label, style = MaterialTheme.typography.labelSmall, fontWeight = if (isSelected) FontWeight.Bold else FontWeight.Medium, color = if (isSelected) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                    }
                }
                }
            }
        }
    }
}

@Composable
private fun DownloadScreen(state: AppUiState, model: AppViewModel) {
    val context = LocalContext.current
    val outputPicker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocumentTree()) { uri: Uri? ->
        uri?.let {
            runCatching { context.contentResolver.takePersistableUriPermission(it, Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION) }
            model.setOptions(state.options.copy(outputTreeUri = it.toString()))
        }
    }
    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(PagePadding),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        item { LinkComposer(state, model) }
        item { VideoOverview(state.video, state.isResolving) }
        item { DownloadPreferences(state, model) { outputPicker.launch(null) } }
        item { CompactProgress(state.progress, model) }
        item { Spacer(Modifier.height(6.dp)) }
    }
}

@Composable
private fun LinkComposer(state: AppUiState, model: AppViewModel) = AppSection(active = state.isResolving) {
    SectionHeader("新建下载", "粘贴链接，解析后选择内容", Icons.Outlined.Link)
    Spacer(Modifier.height(16.dp))
    OutlinedTextField(
        value = state.input, onValueChange = model::setInput,
        modifier = Modifier.fillMaxWidth(), singleLine = true,
        shape = RoundedCornerShape(14.dp),
        placeholder = { Text("BV、av、b23.tv、ep 或 ss 链接") },
        leadingIcon = { Icon(Icons.Outlined.ContentPaste, null) },
        trailingIcon = { if (state.input.isNotBlank()) IconButton(onClick = { model.setInput("") }) { Icon(Icons.Outlined.Close, "清空") } },
    )
    Spacer(Modifier.height(12.dp))
    Button(
        onClick = model::resolve, enabled = state.input.isNotBlank() && !state.isResolving,
        modifier = Modifier.fillMaxWidth().height(54.dp), shape = RoundedCornerShape(14.dp),
    ) {
        if (state.isResolving) CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp, color = MaterialTheme.colorScheme.onPrimary)
        else Icon(Icons.Outlined.Search, null)
        Spacer(Modifier.width(9.dp)); Text(if (state.isResolving) "正在解析资源" else "解析视频", fontWeight = FontWeight.SemiBold)
    }
}

@Composable
private fun VideoOverview(video: VideoInfo?, loading: Boolean) = AppSection {
    SectionHeader("视频信息", video?.let { resourceLabel(it.kind) } ?: "等待解析", Icons.Outlined.Movie)
    Spacer(Modifier.height(16.dp))
    AnimatedContent(video, label = "video-overview") { value ->
        if (value == null) EmptyVideoState(loading) else Column {
            val context = LocalContext.current
            val coverRequest: ImageRequest = remember(value.coverUrl) {
                ImageRequest.Builder(context)
                    .data(value.coverUrl)
                    .httpHeaders(
                        NetworkHeaders.Builder()
                            .set("Referer", "https://www.bilibili.com/")
                            .set(
                                "User-Agent",
                                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 " +
                                    "(KHTML, like Gecko) Chrome/138.0.0.0 Safari/537.36",
                            )
                            .build(),
                    )
                    .build()
            }
            AsyncImage(
                model = coverRequest, contentDescription = "视频封面", contentScale = ContentScale.Crop,
                onError = { state -> Log.w("CoverImage", "Cover load failed", state.result.throwable) },
                modifier = Modifier.fillMaxWidth().aspectRatio(16f / 9f).clip(RoundedCornerShape(16.dp)).background(MaterialTheme.colorScheme.surfaceContainerHighest),
            )
            Spacer(Modifier.height(14.dp))
            Text(value.title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold, maxLines = 2, overflow = TextOverflow.Ellipsis)
            if (value.uploader.isNotBlank()) {
                Spacer(Modifier.height(4.dp))
                Text(value.uploader, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Spacer(Modifier.height(14.dp))
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Metric("分P数量", value.episodes.size.toString(), Modifier.weight(1f))
                    Metric("视频时长", formatDuration(value.durationSeconds), Modifier.weight(1f))
                    Metric("字幕轨道", value.subtitleCount.toString(), Modifier.weight(1f))
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Metric("视频大小", formatBytes(value.estimatedVideoBytes), Modifier.weight(1f))
                    Metric("台本大小", formatBytes(value.estimatedTranscriptBytes), Modifier.weight(1f))
                    Spacer(Modifier.weight(1f))
                }
            }
        }
    }
}

@Composable
private fun EmptyVideoState(loading: Boolean) {
    Box(
        Modifier.fillMaxWidth().height(170.dp).clip(RoundedCornerShape(16.dp)).background(MaterialTheme.colorScheme.surfaceContainer),
        contentAlignment = Alignment.Center,
    ) {
        Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(10.dp)) {
            BrandMark(52.dp, muted = true)
            Text(if (loading) "正在读取视频信息" else "视频封面与信息将在这里显示", color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

@Composable
private fun DownloadPreferences(state: AppUiState, model: AppViewModel, onPickOutput: () -> Unit) = AppSection {
    var episodePickerOpen by remember { mutableStateOf(false) }
    var qualityPickerOpen by remember { mutableStateOf(false) }
    val selectedQuality = state.video?.qualities?.firstOrNull { it.id == state.options.qualityId }
    val qualityLabel = selectedQuality?.label ?: "自动最佳"
    SectionHeader("下载设置", "$qualityLabel · MP4 · 断点续传", Icons.Outlined.Tune)
    Spacer(Modifier.height(14.dp))
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        SettingChip("字幕", Icons.Outlined.Subtitles, state.options.downloadSubtitles) { model.setOptions(state.options.copy(downloadSubtitles = !state.options.downloadSubtitles)) }
        SettingChip("台本", Icons.Outlined.Description, state.options.generateTranscript) { model.setOptions(state.options.copy(generateTranscript = !state.options.generateTranscript)) }
        SettingChip("ASR", Icons.Outlined.GraphicEq, state.options.enableAsr) { model.setOptions(state.options.copy(enableAsr = !state.options.enableAsr)) }
    }
    Spacer(Modifier.height(14.dp))
    Surface(
        onClick = { qualityPickerOpen = true }, enabled = state.video != null,
        shape = RoundedCornerShape(14.dp), color = MaterialTheme.colorScheme.surfaceContainerLow,
        border = androidx.compose.foundation.BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
    ) {
        Row(Modifier.fillMaxWidth().padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.Outlined.HighQuality, null, tint = MaterialTheme.colorScheme.primary)
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text("视频清晰度", fontWeight = FontWeight.SemiBold)
                Text(
                    if (selectedQuality == null) "自动选择当前账号可用的最佳画质" else "已选择 ${selectedQuality.label}",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            Text(qualityLabel, style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.primary)
            Spacer(Modifier.width(8.dp))
            Icon(Icons.Outlined.ChevronRight, null)
        }
    }
    if ((state.video?.episodes?.size ?: 0) > 1) {
        Spacer(Modifier.height(14.dp))
        Surface(
            onClick = { episodePickerOpen = true }, shape = RoundedCornerShape(14.dp),
            color = MaterialTheme.colorScheme.surfaceContainerLow,
            border = androidx.compose.foundation.BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
        ) {
            Row(Modifier.fillMaxWidth().padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.AutoMirrored.Outlined.PlaylistPlay, null, tint = MaterialTheme.colorScheme.primary)
                Spacer(Modifier.width(12.dp))
                Column(Modifier.weight(1f)) {
                    Text("分 P / 选集", fontWeight = FontWeight.SemiBold)
                    Text("已选择 ${state.options.selectedEpisodeIndexes.size} / ${state.video?.episodes?.size ?: 0} 集", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                Icon(Icons.Outlined.ChevronRight, null)
            }
        }
    }
    Spacer(Modifier.height(14.dp))
    Surface(
        onClick = onPickOutput, shape = RoundedCornerShape(14.dp),
        color = MaterialTheme.colorScheme.surfaceContainerLow,
        border = androidx.compose.foundation.BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
    ) {
        Row(Modifier.fillMaxWidth().padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.Outlined.FolderOpen, null, tint = MaterialTheme.colorScheme.primary)
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text("输出目录", fontWeight = FontWeight.SemiBold)
                Text(if (state.options.outputTreeUri == null) "应用专属下载目录" else "已授权自定义目录", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Icon(Icons.Outlined.ChevronRight, null)
        }
    }
    Spacer(Modifier.height(14.dp))
    Button(
        onClick = model::inspectDownload, enabled = state.video != null,
        modifier = Modifier.fillMaxWidth().height(56.dp), shape = RoundedCornerShape(14.dp),
    ) { Icon(Icons.Outlined.Download, null); Spacer(Modifier.width(9.dp)); Text("开始下载", fontWeight = FontWeight.Bold) }
    if (episodePickerOpen) {
        EpisodePickerDialog(
            episodes = state.video?.episodes.orEmpty(), selected = state.options.selectedEpisodeIndexes,
            onDismiss = { episodePickerOpen = false },
            onConfirm = { model.setOptions(state.options.copy(selectedEpisodeIndexes = it)); episodePickerOpen = false },
        )
    }
    if (qualityPickerOpen) {
        QualityPickerDialog(
            qualities = state.video?.qualities.orEmpty(), selectedId = state.options.qualityId,
            onDismiss = { qualityPickerOpen = false },
            onSelect = { model.setOptions(state.options.copy(qualityId = it)); qualityPickerOpen = false },
        )
    }
}

@Composable
private fun QualityPickerDialog(qualities: List<Quality>, selectedId: Int?, onDismiss: () -> Unit, onSelect: (Int?) -> Unit) {
    Dialog(onDismissRequest = onDismiss) {
        Surface(shape = RoundedCornerShape(24.dp), color = MaterialTheme.colorScheme.surface, tonalElevation = 6.dp) {
            Column(Modifier.fillMaxWidth().padding(vertical = 10.dp)) {
                Row(Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text("视频清晰度", style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
                        Text("实际画质以账号权限和片源为准", color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    IconButton(onClick = onDismiss) { Icon(Icons.Outlined.Close, "关闭") }
                }
                LazyColumn(Modifier.heightIn(max = 460.dp), contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp)) {
                    item(key = "auto") {
                        QualityChoice("自动最佳", "优先选择当前可用的最高画质", selectedId == null) { onSelect(null) }
                    }
                    items(qualities.size, key = { qualities[it].id }) { index ->
                        val quality = qualities[index]
                        QualityChoice(quality.label, quality.codec?.takeIf(String::isNotBlank) ?: "B站返回的可用画质", selectedId == quality.id) { onSelect(quality.id) }
                    }
                }
            }
        }
    }
}

@Composable
private fun QualityChoice(title: String, detail: String, selected: Boolean, onClick: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).clickable(onClick = onClick)
            .background(if (selected) MaterialTheme.colorScheme.primaryContainer.copy(alpha = 0.55f) else Color.Transparent)
            .padding(horizontal = 10.dp, vertical = 9.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        RadioButton(selected = selected, onClick = onClick)
        Spacer(Modifier.width(8.dp))
        Column(Modifier.weight(1f)) {
            Text(title, fontWeight = FontWeight.SemiBold)
            Text(detail, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

@Composable
private fun EpisodePickerDialog(episodes: List<Episode>, selected: Set<Int>, onDismiss: () -> Unit, onConfirm: (Set<Int>) -> Unit) {
    var draft by remember(episodes, selected) { mutableStateOf(selected.ifEmpty { setOf(episodes.firstOrNull()?.index ?: 1) }) }
    val allSelected = episodes.isNotEmpty() && draft.size == episodes.size
    Dialog(onDismissRequest = onDismiss, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(
            Modifier.fillMaxWidth().fillMaxHeight(0.82f).padding(horizontal = 14.dp),
            shape = RoundedCornerShape(26.dp), color = MaterialTheme.colorScheme.surface, tonalElevation = 6.dp,
        ) {
            Column {
                Row(Modifier.fillMaxWidth().padding(20.dp), verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) { Text("选择分 P", style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold); Text("将按列表顺序依次下载", color = MaterialTheme.colorScheme.onSurfaceVariant) }
                    IconButton(onClick = onDismiss) { Icon(Icons.Outlined.Close, "关闭") }
                }
                FilledTonalButton(
                    onClick = { draft = toggleAllEpisodes(episodes.map(Episode::index).toSet(), draft) },
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 20.dp).height(48.dp),
                    shape = RoundedCornerShape(14.dp),
                ) {
                    Icon(if (allSelected) Icons.Outlined.Deselect else Icons.Outlined.SelectAll, null)
                    Spacer(Modifier.width(8.dp))
                    Text(if (allSelected) "取消全选" else "全选全部 ${episodes.size} 集", fontWeight = FontWeight.SemiBold)
                    Spacer(Modifier.weight(1f))
                    Text("已选 ${draft.size}", style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                Spacer(Modifier.height(10.dp))
                LazyColumn(Modifier.weight(1f), contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    items(episodes.size, key = { episodes[it].index }) { position ->
                        val episode = episodes[position]
                        val checked = episode.index in draft
                        Row(
                            Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).clickable {
                                draft = if (checked) draft - episode.index else draft + episode.index
                            }.background(if (checked) MaterialTheme.colorScheme.primaryContainer.copy(alpha = 0.55f) else androidx.compose.ui.graphics.Color.Transparent).padding(horizontal = 12.dp, vertical = 9.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Checkbox(checked, onCheckedChange = { value -> draft = if (value) draft + episode.index else draft - episode.index })
                            Spacer(Modifier.width(8.dp))
                            Column(Modifier.weight(1f)) { Text("P${episode.index}  ${episode.title}", fontWeight = FontWeight.SemiBold, maxLines = 2, overflow = TextOverflow.Ellipsis); if (episode.durationSeconds > 0) Text(formatDuration(episode.durationSeconds), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
                        }
                    }
                }
                Button(
                    onClick = { onConfirm(draft) }, enabled = draft.isNotEmpty(),
                    modifier = Modifier.fillMaxWidth().padding(20.dp).height(52.dp), shape = RoundedCornerShape(14.dp),
                ) { Text(if (draft.isEmpty()) "请至少选择一集" else "下载所选 ${draft.size} 集", fontWeight = FontWeight.Bold) }
            }
        }
    }
}

internal fun toggleAllEpisodes(allEpisodeIds: Set<Int>, selectedIds: Set<Int>): Set<Int> =
    if (allEpisodeIds.isNotEmpty() && selectedIds.containsAll(allEpisodeIds)) emptySet() else allEpisodeIds

@Composable
private fun CompactProgress(progress: TaskProgress, model: AppViewModel) = AppSection(active = progress.status in setOf(TaskStatus.DOWNLOADING, TaskStatus.MERGING, TaskStatus.SUBTITLES, TaskStatus.TRANSCRIPT)) {
    SectionHeader("任务进度", progress.message, Icons.Outlined.Downloading)
    Spacer(Modifier.height(16.dp))
    ProgressSummary(progress)
    AnimatedVisibility(progress.status in setOf(TaskStatus.READY, TaskStatus.DOWNLOADING, TaskStatus.MERGING, TaskStatus.PAUSED)) {
        Row(Modifier.fillMaxWidth().padding(top = 14.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            FilledTonalButton(
                onClick = if (progress.status == TaskStatus.PAUSED) model::resumeDownload else model::pauseDownload,
                modifier = Modifier.weight(1f), shape = RoundedCornerShape(12.dp),
            ) { Icon(if (progress.status == TaskStatus.PAUSED) Icons.Outlined.PlayArrow else Icons.Outlined.Pause, null); Spacer(Modifier.width(6.dp)); Text(if (progress.status == TaskStatus.PAUSED) "继续" else "暂停") }
            OutlinedButton(onClick = model::cancelDownload, modifier = Modifier.weight(1f), shape = RoundedCornerShape(12.dp)) { Icon(Icons.Outlined.Close, null); Spacer(Modifier.width(6.dp)); Text("取消") }
        }
    }
}

@Composable
private fun ProgressSummary(progress: TaskProgress) {
    val animated by animateFloatAsState(progress.percent / 100f, animationSpec = tween(520), label = "progress")
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.width(64.dp), contentAlignment = Alignment.CenterStart) {
            Box(Modifier.size(48.dp), contentAlignment = Alignment.Center) {
            CircularProgressIndicator(progress = { 1f }, modifier = Modifier.size(48.dp), strokeWidth = 5.dp, color = MaterialTheme.colorScheme.surfaceContainerHighest)
            CircularProgressIndicator(progress = { animated }, modifier = Modifier.size(48.dp), strokeWidth = 5.dp, trackColor = Color.Transparent)
            Text("${progress.percent}%", style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.Bold)
            }
        }
        Spacer(Modifier.width(14.dp))
        Column(Modifier.weight(1f).heightIn(min = 48.dp), verticalArrangement = Arrangement.Center, horizontalAlignment = Alignment.Start) {
            Text(stageLabel(progress.stage), style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
            Spacer(Modifier.height(4.dp))
            Text(statusLabel(progress.status), color = MaterialTheme.colorScheme.primary, style = MaterialTheme.typography.bodyMedium)
            if (progress.bytesPerSecond > 0) Text("${formatBytes(progress.bytesPerSecond)}/s · ${progress.chunksDone}/${progress.chunksTotal} 分片", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

@Composable
private fun TaskScreen(progress: TaskProgress, model: AppViewModel) = LazyColumn(
    modifier = Modifier.fillMaxSize(), contentPadding = PaddingValues(PagePadding), verticalArrangement = Arrangement.spacedBy(14.dp),
) {
    item { CompactProgress(progress, model) }
    item { AppSection { SectionHeader("处理流程", "登录、解析、下载与输出", Icons.Outlined.Route); Spacer(Modifier.height(18.dp)); Workflow(progress.stage, progress.status) } }
}

@Composable
private fun Workflow(stage: TaskStage, status: TaskStatus) {
    val stages = listOf(TaskStage.LOGIN, TaskStage.RESOLVE, TaskStage.VIDEO, TaskStage.MERGE, TaskStage.SUBTITLE, TaskStage.RESULT)
    Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
        stages.forEachIndexed { index, item ->
            val done = item.ordinal < stage.ordinal || status == TaskStatus.COMPLETED
            val active = item == stage && status !in setOf(TaskStatus.IDLE, TaskStatus.COMPLETED)
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.width(64.dp), horizontalAlignment = Alignment.Start) {
                    Surface(shape = CircleShape, color = when { done -> MaterialTheme.colorScheme.primary; active -> MaterialTheme.colorScheme.primaryContainer; else -> MaterialTheme.colorScheme.surfaceContainerHighest }) {
                        Box(Modifier.size(32.dp), contentAlignment = Alignment.Center) {
                            if (done) Icon(Icons.Outlined.Check, null, Modifier.size(18.dp), tint = MaterialTheme.colorScheme.onPrimary)
                            else Text((index + 1).toString(), style = MaterialTheme.typography.labelMedium)
                        }
                    }
                    if (index < stages.lastIndex) Box(Modifier.padding(start = 15.dp).width(2.dp).height(24.dp).background(if (done) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.outlineVariant))
                }
                Spacer(Modifier.width(14.dp)); Text(stageLabel(item), fontWeight = if (active) FontWeight.Bold else FontWeight.Medium, color = if (active || done) MaterialTheme.colorScheme.onSurface else MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
    }
}

@Composable
private fun FilesScreen(files: List<DownloadResultEntity>, model: AppViewModel) {
    val context = LocalContext.current
    var selectionMode by remember { mutableStateOf(false) }
    var selectedIds by remember { mutableStateOf(emptySet<String>()) }
    var batchRemovalOpen by remember { mutableStateOf(false) }
    var renameTarget by remember { mutableStateOf<DownloadResultEntity?>(null) }
    var detailsTarget by remember { mutableStateOf<DownloadResultEntity?>(null) }
    var deleteTarget by remember { mutableStateOf<DownloadResultEntity?>(null) }
    var moveTarget by remember { mutableStateOf<DownloadResultEntity?>(null) }
    val movePicker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocumentTree()) { uri ->
        val file = moveTarget
        if (uri != null && file != null) {
            runCatching { context.contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION) }
            model.moveFile(file, uri)
        }
        moveTarget = null
    }
    LaunchedEffect(files) {
        selectedIds = selectedIds.intersect(files.mapTo(mutableSetOf()) { it.id })
        if (files.isEmpty()) selectionMode = false
    }
    LazyColumn(
        Modifier.fillMaxSize(),
        contentPadding = PaddingValues(PagePadding),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            Row(Modifier.fillMaxWidth().padding(horizontal = 2.dp, vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("本地文件", style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
                    Text(
                        if (files.isEmpty()) "完成的内容会自动出现在这里" else if (selectionMode) "已选择 ${selectedIds.size} / ${files.size} 个文件" else "${files.size} 个文件 · 默认保存到系统下载目录",
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                if (files.isNotEmpty()) {
                    TextButton(onClick = {
                        selectionMode = !selectionMode
                        if (!selectionMode) selectedIds = emptySet()
                    }) {
                        Icon(if (selectionMode) Icons.Outlined.Close else Icons.Outlined.Checklist, null, Modifier.size(19.dp))
                        Spacer(Modifier.width(6.dp))
                        Text(if (selectionMode) "完成" else "选择")
                    }
                }
            }
        }
        if (selectionMode) {
            item {
                Surface(
                    shape = RoundedCornerShape(16.dp), color = MaterialTheme.colorScheme.surfaceContainerLow,
                    border = androidx.compose.foundation.BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
                ) {
                    Row(Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                        TextButton(onClick = { selectedIds = if (selectedIds.size == files.size) emptySet() else files.mapTo(mutableSetOf()) { it.id } }) {
                            Icon(if (selectedIds.size == files.size) Icons.Outlined.Deselect else Icons.Outlined.SelectAll, null)
                            Spacer(Modifier.width(6.dp))
                            Text(if (selectedIds.size == files.size) "取消全选" else "全选")
                        }
                        Spacer(Modifier.weight(1f))
                        FilledTonalButton(
                            onClick = { batchRemovalOpen = true }, enabled = selectedIds.isNotEmpty(), shape = RoundedCornerShape(12.dp),
                        ) {
                            Icon(Icons.Outlined.RemoveCircleOutline, null, Modifier.size(19.dp))
                            Spacer(Modifier.width(6.dp))
                            Text("移除 ${selectedIds.size}")
                        }
                    }
                }
            }
        }
        if (files.isEmpty()) {
            item { AppSection { EmptyMessage(Icons.Outlined.Inventory2, "还没有下载记录") } }
        } else {
            items(files.size, key = { files[it].id }) { index ->
                DownloadedFileRow(
                    file = files[index],
                    selectionMode = selectionMode,
                    selected = files[index].id in selectedIds,
                    onToggleSelection = { selectedIds = if (files[index].id in selectedIds) selectedIds - files[index].id else selectedIds + files[index].id },
                    onStartSelection = { selectionMode = true; selectedIds = selectedIds + files[index].id },
                    onOpen = { openDownloadedFile(context, files[index]) },
                    onRename = { renameTarget = files[index] },
                    onMove = { moveTarget = files[index]; movePicker.launch(null) },
                    onShare = { shareDownloadedFile(context, files[index]) },
                    onDetails = { detailsTarget = files[index] },
                    onDelete = { deleteTarget = files[index] },
                )
            }
        }
        item { Spacer(Modifier.height(8.dp)) }
    }
    renameTarget?.let { file -> RenameFileDialog(file, onDismiss = { renameTarget = null }) { name -> model.renameFile(file, name); renameTarget = null } }
    detailsTarget?.let { file -> FileDetailsDialog(file) { detailsTarget = null } }
    deleteTarget?.let { file ->
        AlertDialog(
            onDismissRequest = { deleteTarget = null },
            icon = { Icon(Icons.Outlined.DeleteSweep, null) },
            title = { Text("选择删除方式") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Text(
                        "“${file.name}”可以只从应用目录中移除，也可以连同设备上的本地文件一起永久删除。",
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    DeleteChoiceRow(
                        icon = Icons.Outlined.RemoveCircleOutline,
                        title = "仅删除目录",
                        description = "从本应用文件目录移除，本地文件保持不变",
                        destructive = false,
                    ) {
                        model.removeFiles(listOf(file), deleteLocalFiles = false)
                        deleteTarget = null
                    }
                    DeleteChoiceRow(
                        icon = Icons.Outlined.DeleteForever,
                        title = "删除本地文件",
                        description = "同时永久删除设备文件，此操作无法撤销",
                        destructive = true,
                    ) {
                        model.removeFiles(listOf(file), deleteLocalFiles = true)
                        deleteTarget = null
                    }
                }
            },
            confirmButton = {},
            dismissButton = { TextButton(onClick = { deleteTarget = null }) { Text("取消") } },
        )
    }
    if (batchRemovalOpen) {
        val selectedFiles = files.filter { it.id in selectedIds }
        AlertDialog(
            onDismissRequest = { batchRemovalOpen = false },
            icon = { Icon(Icons.Outlined.Inventory2, null) },
            title = { Text("移除所选文件") },
            text = { Text("已选择 ${selectedFiles.size} 个项目。可以只从本应用列表移除并保留本地文件，也可以同时从设备永久删除文件。") },
            confirmButton = {
                Button(onClick = {
                    model.removeFiles(selectedFiles, deleteLocalFiles = true)
                    batchRemovalOpen = false; selectionMode = false; selectedIds = emptySet()
                }) { Text("删除本地文件") }
            },
            dismissButton = {
                Row {
                    TextButton(onClick = { batchRemovalOpen = false }) { Text("取消") }
                    TextButton(onClick = {
                        model.removeFiles(selectedFiles, deleteLocalFiles = false)
                        batchRemovalOpen = false; selectionMode = false; selectedIds = emptySet()
                    }) { Text("仅删除目录") }
                }
            },
        )
    }
}

@Composable
private fun DeleteChoiceRow(
    icon: androidx.compose.ui.graphics.vector.ImageVector,
    title: String,
    description: String,
    destructive: Boolean,
    onClick: () -> Unit,
) {
    val color = if (destructive) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.primary
    val container = if (destructive) {
        MaterialTheme.colorScheme.errorContainer.copy(alpha = 0.34f)
    } else {
        MaterialTheme.colorScheme.primaryContainer.copy(alpha = 0.42f)
    }
    Surface(
        modifier = Modifier.fillMaxWidth().clickable(onClick = onClick),
        shape = RoundedCornerShape(15.dp),
        color = container,
        border = androidx.compose.foundation.BorderStroke(1.dp, color.copy(alpha = 0.28f)),
    ) {
        Row(Modifier.padding(horizontal = 14.dp, vertical = 12.dp), verticalAlignment = Alignment.CenterVertically) {
            Icon(icon, null, Modifier.size(22.dp), tint = color)
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text(title, fontWeight = FontWeight.SemiBold, color = color)
                Text(description, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Icon(Icons.Outlined.ChevronRight, null, Modifier.size(20.dp), tint = color.copy(alpha = 0.7f))
        }
    }
}

@OptIn(androidx.compose.foundation.ExperimentalFoundationApi::class)
@Composable
private fun DownloadedFileRow(
    file: DownloadResultEntity,
    selectionMode: Boolean,
    selected: Boolean,
    onToggleSelection: () -> Unit,
    onStartSelection: () -> Unit,
    onOpen: () -> Unit,
    onRename: () -> Unit,
    onMove: () -> Unit,
    onShare: () -> Unit,
    onDetails: () -> Unit,
    onDelete: () -> Unit,
) {
    var menuOpen by remember { mutableStateOf(false) }
    val icon = when (file.kind) {
        "VIDEO" -> Icons.Outlined.SmartDisplay
        "SUBTITLE" -> Icons.Outlined.Subtitles
        else -> Icons.Outlined.Description
    }
    Surface(
        modifier = Modifier.fillMaxWidth().animateContentSize(tween(260)).combinedClickable(
            onClick = { if (selectionMode) onToggleSelection() else onOpen() },
            onLongClick = { if (selectionMode) onToggleSelection() else onStartSelection() },
        ),
        shape = RoundedCornerShape(18.dp),
        color = if (selected) MaterialTheme.colorScheme.primaryContainer.copy(alpha = 0.48f) else MaterialTheme.colorScheme.surface,
        border = androidx.compose.foundation.BorderStroke(1.dp, if (selected) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.outlineVariant),
        shadowElevation = 1.dp,
    ) {
        Row(Modifier.padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
            Surface(shape = RoundedCornerShape(14.dp), color = MaterialTheme.colorScheme.primaryContainer) {
                Icon(icon, null, Modifier.padding(12.dp).size(22.dp), tint = MaterialTheme.colorScheme.primary)
            }
            Spacer(Modifier.width(13.dp))
            Column(Modifier.weight(1f)) {
                Text(file.name, fontWeight = FontWeight.SemiBold, maxLines = 2, overflow = TextOverflow.Ellipsis)
                Spacer(Modifier.height(4.dp))
                Text(
                    "${fileKindLabel(file.kind)} · ${formatBytes(file.bytes)} · ${formatFileTime(file.createdAt)}",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            if (selectionMode) {
                Checkbox(checked = selected, onCheckedChange = { onToggleSelection() })
            } else Box {
                IconButton(onClick = { menuOpen = true }) { Icon(Icons.Outlined.MoreVert, "文件操作") }
                DropdownMenu(expanded = menuOpen, onDismissRequest = { menuOpen = false }, shape = RoundedCornerShape(16.dp)) {
                    FileMenuItem(Icons.Outlined.DriveFileRenameOutline, "重命名") { menuOpen = false; onRename() }
                    FileMenuItem(Icons.AutoMirrored.Outlined.DriveFileMove, "移动到") { menuOpen = false; onMove() }
                    FileMenuItem(Icons.Outlined.Share, "分享") { menuOpen = false; onShare() }
                    FileMenuItem(Icons.Outlined.Info, "文件详情") { menuOpen = false; onDetails() }
                    HorizontalDivider(Modifier.padding(vertical = 4.dp))
                    DropdownMenuItem(
                        text = { Text("删除", color = MaterialTheme.colorScheme.error) },
                        leadingIcon = { Icon(Icons.Outlined.DeleteOutline, null, tint = MaterialTheme.colorScheme.error) },
                        onClick = { menuOpen = false; onDelete() },
                    )
                }
            }
        }
    }
}

@Composable
private fun FileMenuItem(icon: androidx.compose.ui.graphics.vector.ImageVector, label: String, onClick: () -> Unit) = DropdownMenuItem(
    text = { Text(label) }, leadingIcon = { Icon(icon, null) }, onClick = onClick,
)

@Composable
private fun RenameFileDialog(file: DownloadResultEntity, onDismiss: () -> Unit, onConfirm: (String) -> Unit) {
    var name by remember(file.id) { mutableStateOf(file.name) }
    AlertDialog(
        onDismissRequest = onDismiss,
        icon = { Icon(Icons.Outlined.DriveFileRenameOutline, null) },
        title = { Text("重命名文件") },
        text = { OutlinedTextField(name, { name = it }, Modifier.fillMaxWidth(), singleLine = true, shape = RoundedCornerShape(13.dp), label = { Text("文件名") }) },
        confirmButton = { Button(onClick = { onConfirm(name) }, enabled = name.isNotBlank()) { Text("保存") } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("取消") } },
    )
}

@Composable
private fun FileDetailsDialog(file: DownloadResultEntity, onDismiss: () -> Unit) = AlertDialog(
    onDismissRequest = onDismiss,
    icon = { Icon(Icons.Outlined.Info, null) },
    title = { Text("文件详情") },
    text = {
        Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
            DetailLine("名称", file.name)
            DetailLine("类型", fileKindLabel(file.kind))
            DetailLine("大小", formatBytes(file.bytes))
            DetailLine("创建时间", formatFullFileTime(file.createdAt))
            DetailLine("存储位置", Uri.parse(file.uri).let { if (it.authority == MediaStore.AUTHORITY) "系统下载目录" else "已授权目录" })
        }
    },
    confirmButton = { TextButton(onClick = onDismiss) { Text("完成") } },
)

@Composable
private fun DetailLine(label: String, value: String) = Row(Modifier.fillMaxWidth()) {
    Text(label, Modifier.width(76.dp), color = MaterialTheme.colorScheme.onSurfaceVariant)
    Text(value, Modifier.weight(1f), fontWeight = FontWeight.Medium)
}

@Composable
private fun ProfilePage(state: AppUiState, model: AppViewModel) = LazyColumn(
    Modifier.fillMaxSize(), contentPadding = PaddingValues(PagePadding), verticalArrangement = Arrangement.spacedBy(16.dp),
) {
    item {
        AnimatedContent(state.account.isLoggedIn, label = "account-state") { loggedIn ->
            if (loggedIn) LoggedInIdentity(state.account, model::verifyLogin)
            else SignedOutIdentity { model.setLoginCenter(true, 0) }
        }
    }
    item {
        Column {
            Text("登录方式", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
            Text("登录由 B站官方页面或接口完成，会话仅加密保存在本机", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Spacer(Modifier.height(10.dp))
            Surface(shape = RoundedCornerShape(18.dp), border = androidx.compose.foundation.BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant)) {
                Column {
                    LoginMethodRow(Icons.Outlined.QrCode2, "扫码登录", "推荐 · 使用 B站 App 确认") { model.setLoginCenter(true, 0) }
                    HorizontalDivider(Modifier.padding(horizontal = 16.dp))
                    LoginMethodRow(Icons.Outlined.PhoneAndroid, "手机验证", "在 B站官方页面完成验证码与风控验证") { model.setLoginCenter(true, 1) }
                    HorizontalDivider(Modifier.padding(horizontal = 16.dp))
                    LoginMethodRow(Icons.Outlined.Key, "Cookie 登录", "扫码不可用时的本地导入方式") { model.setLoginCenter(true, 2) }
                }
            }
        }
    }
    item {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.Outlined.Security, null, tint = MaterialTheme.colorScheme.primary)
            Spacer(Modifier.width(10.dp))
            Column(Modifier.weight(1f)) {
                Text("本地会话保护", fontWeight = FontWeight.SemiBold)
                Text("Cookie 使用 Android Keystore 加密，不会上传到第三方", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
    }
    if (state.account.isLoggedIn) {
        item {
            OutlinedButton(onClick = model::logout, Modifier.fillMaxWidth().height(50.dp), shape = RoundedCornerShape(15.dp)) {
                Icon(Icons.AutoMirrored.Outlined.Logout, null); Spacer(Modifier.width(8.dp)); Text("退出当前账号")
            }
        }
    }
}

@Composable
private fun LoggedInIdentity(account: Account, onVerify: () -> Unit) {
    Column(Modifier.fillMaxWidth()) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            AsyncImage(account.avatarUrl, "账号头像", Modifier.size(78.dp).clip(CircleShape).background(MaterialTheme.colorScheme.surfaceContainerHighest), contentScale = ContentScale.Crop)
            Spacer(Modifier.width(16.dp))
            Column(Modifier.weight(1f)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(account.nickname, style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
                    Spacer(Modifier.width(7.dp)); Icon(Icons.Outlined.Verified, null, Modifier.size(18.dp), tint = MaterialTheme.colorScheme.primary)
                }
                Text(account.vipLabel.ifBlank { "普通会员" }, color = MaterialTheme.colorScheme.primary, fontWeight = FontWeight.Medium)
                Text("UID ${account.uid ?: "-"}", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            IconButton(onClick = onVerify) { Icon(Icons.Outlined.Refresh, "重新验证") }
        }
        Spacer(Modifier.height(14.dp))
        StatusBanner("登录状态已验证，可请求账号有权访问的资源", true)
    }
}

@Composable
private fun SignedOutIdentity(onLogin: () -> Unit) {
    Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {
        BrandMark(72.dp)
        Spacer(Modifier.height(14.dp))
        Text("登录 B站账号", style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
        Text("同步验证会员、清晰度与字幕访问权限", color = MaterialTheme.colorScheme.onSurfaceVariant)
        Spacer(Modifier.height(18.dp))
        Button(onClick = onLogin, Modifier.fillMaxWidth().height(52.dp), shape = RoundedCornerShape(15.dp)) {
            Icon(Icons.AutoMirrored.Outlined.Login, null); Spacer(Modifier.width(8.dp)); Text("安全登录")
        }
    }
}

@Composable
private fun LoginMethodRow(icon: androidx.compose.ui.graphics.vector.ImageVector, title: String, subtitle: String, onClick: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().clickable(onClick = onClick).padding(horizontal = 16.dp, vertical = 14.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(icon, null, tint = MaterialTheme.colorScheme.primary)
        Spacer(Modifier.width(13.dp))
        Column(Modifier.weight(1f)) {
            Text(title, fontWeight = FontWeight.SemiBold)
            Text(subtitle, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        Icon(Icons.Outlined.ChevronRight, null, tint = MaterialTheme.colorScheme.outline)
    }
}

@Composable
private fun AccountIdentity(account: Account) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        AsyncImage(account.avatarUrl, "账号头像", Modifier.size(64.dp).clip(CircleShape).background(MaterialTheme.colorScheme.surfaceContainerHighest), contentScale = ContentScale.Crop)
        Spacer(Modifier.width(14.dp))
        Column {
            Text(account.nickname, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
            Text("UID ${account.uid ?: "-"} · ${account.vipLabel.ifBlank { "普通会员" }}", color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun LoginCenter(state: AppUiState, model: AppViewModel) {
    val context = LocalContext.current
    val cookieFilePicker = rememberLauncherForActivityResult(ActivityResultContracts.GetContent()) { uri ->
        uri?.let { runCatching { context.contentResolver.openInputStream(it)?.bufferedReader()?.use { reader -> reader.readText() } }.getOrNull()?.let(model::importCookieFile) }
    }
    var tab by remember(state.loginCenterOpen, state.loginTab) { mutableIntStateOf(state.loginTab) }
    var cookie by remember { mutableStateOf("") }
    Dialog(onDismissRequest = { model.setLoginCenter(false) }, properties = DialogProperties(usePlatformDefaultWidth = false, dismissOnClickOutside = true)) {
        Surface(
            modifier = Modifier.fillMaxWidth().fillMaxHeight(0.94f).padding(horizontal = 10.dp),
            shape = RoundedCornerShape(26.dp), color = MaterialTheme.colorScheme.surface,
            tonalElevation = 6.dp,
        ) {
            Column {
                Row(Modifier.fillMaxWidth().padding(20.dp), verticalAlignment = Alignment.CenterVertically) {
                    BrandMark(44.dp)
                    Spacer(Modifier.width(12.dp))
                    Column(Modifier.weight(1f)) { Text("登录中心", style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold); Text("会话加密保存在本机", color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall) }
                    IconButton(onClick = { model.setLoginCenter(false) }) { Icon(Icons.Outlined.Close, "关闭") }
                }
                SecondaryTabRow(tab) {
                    listOf("扫码", "手机验证码", "Cookie").forEachIndexed { index, label -> Tab(selected = tab == index, onClick = { tab = index }, text = { Text(label) }) }
                }
                AnimatedContent(tab, label = "login-method", modifier = Modifier.weight(1f)) { page ->
                    when (page) {
                        0 -> QrLoginContent(state, model)
                        1 -> SmsLoginContent(model)
                        else -> CookieLoginContent(cookie, { cookie = it }, { cookieFilePicker.launch("text/*") }) { model.saveManualCookie(cookie); cookie = "" }
                    }
                }
            }
        }
    }
}

@Composable
private fun QrLoginContent(state: AppUiState, model: AppViewModel) = LazyColumn(
    modifier = Modifier.fillMaxSize(), contentPadding = PaddingValues(22.dp), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(14.dp),
) {
    item { Text("使用 B站 App 扫码", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold) }
    item { Text("推荐方式，确认后将自动验证登录状态", color = MaterialTheme.colorScheme.onSurfaceVariant) }
    item {
        Surface(shape = RoundedCornerShape(20.dp), color = androidx.compose.ui.graphics.Color.White, border = androidx.compose.foundation.BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant)) {
            Box(Modifier.size(244.dp).padding(16.dp), contentAlignment = Alignment.Center) {
                if (state.qrUrl == null) Icon(Icons.Outlined.QrCode2, null, Modifier.size(72.dp), tint = MaterialTheme.colorScheme.outline)
                else Image(qrBitmap(state.qrUrl).asImageBitmap(), "B站官方登录二维码", Modifier.fillMaxSize())
            }
        }
    }
    item { StatusBanner(state.loginMessage ?: "点击下方按钮获取官方二维码", state.qrUrl != null) }
    item { Button(onClick = model::startQrLogin, Modifier.fillMaxWidth().height(52.dp), shape = RoundedCornerShape(14.dp)) { Icon(Icons.Outlined.QrCode2, null); Spacer(Modifier.width(8.dp)); Text(if (state.qrUrl == null) "获取二维码" else "刷新二维码") } }
}

@Composable
private fun SmsLoginContent(model: AppViewModel) = Column(Modifier.fillMaxSize().padding(20.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
    var sessionDetected by remember { mutableStateOf(false) }
    Row(verticalAlignment = Alignment.CenterVertically) {
        Surface(shape = CircleShape, color = MaterialTheme.colorScheme.primaryContainer) { Icon(Icons.Outlined.PhoneAndroid, null, Modifier.padding(10.dp), tint = MaterialTheme.colorScheme.primary) }
        Spacer(Modifier.width(12.dp))
        Column { Text("手机验证码登录", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold); Text("由 B站官方页面完成验证", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
    }
    OfficialLoginWebView(
        modifier = Modifier.fillMaxWidth().weight(1f),
        onSessionReady = { cookie ->
            if (!sessionDetected) {
                sessionDetected = true
                model.saveSmsCookie(cookie)
            }
        },
    )
    StatusBanner(if (sessionDetected) "已获取登录会话，正在验证账号" else "仅显示 B站官方登录页，完成验证后将自动收口", sessionDetected)
    Button(
        onClick = {
            val manager = CookieManager.getInstance(); manager.flush()
            val cookie = listOf("https://www.bilibili.com", "https://passport.bilibili.com", "https://api.bilibili.com")
                .mapNotNull(manager::getCookie).flatMap { it.split(';') }.map(String::trim).filter(String::isNotBlank).distinct().joinToString("; ")
            if (cookie.isNotBlank()) model.saveSmsCookie(cookie) else model.saveSmsCookie("")
        },
        modifier = Modifier.fillMaxWidth().height(52.dp), shape = RoundedCornerShape(14.dp),
    ) { Icon(Icons.Outlined.VerifiedUser, null); Spacer(Modifier.width(8.dp)); Text("验证并保存登录状态") }
}

@Composable
private fun CookieLoginContent(cookie: String, onCookie: (String) -> Unit, onImport: () -> Unit, onSave: () -> Unit) = LazyColumn(
    Modifier.fillMaxSize(), contentPadding = PaddingValues(20.dp), verticalArrangement = Arrangement.spacedBy(14.dp),
) {
    item { Text("Cookie 登录", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold) }
    item { Text("扫码或手机验证不可用时使用。仅读取 bilibili.com 会话，不会上传。", color = MaterialTheme.colorScheme.onSurfaceVariant) }
    item { OutlinedButton(onClick = onImport, Modifier.fillMaxWidth().height(50.dp), shape = RoundedCornerShape(14.dp)) { Icon(Icons.Outlined.UploadFile, null); Spacer(Modifier.width(8.dp)); Text("导入 Netscape Cookie 文件") } }
    item { OutlinedTextField(value = cookie, onValueChange = onCookie, Modifier.fillMaxWidth(), minLines = 6, maxLines = 10, shape = RoundedCornerShape(14.dp), label = { Text("手动 Cookie") }, placeholder = { Text("SESSDATA=...; bili_jct=...") }) }
    item { Button(onClick = onSave, Modifier.fillMaxWidth().height(52.dp), shape = RoundedCornerShape(14.dp)) { Icon(Icons.Outlined.Lock, null); Spacer(Modifier.width(8.dp)); Text("验证并安全保存") } }
}

@Composable
private fun OfficialLoginWebView(modifier: Modifier = Modifier, onSessionReady: (String) -> Unit) {
    AndroidView(
        modifier = modifier.clip(RoundedCornerShape(16.dp)).border(1.dp, MaterialTheme.colorScheme.outlineVariant, RoundedCornerShape(16.dp)),
        factory = { context ->
            CookieManager.getInstance().setAcceptCookie(true)
            WebView(context).apply {
                CookieManager.getInstance().setAcceptThirdPartyCookies(this, true)
                settings.javaScriptEnabled = true; settings.domStorageEnabled = true
                settings.userAgentString = settings.userAgentString.replace("; wv", "") + " BiliDroid/1.0"
                settings.allowFileAccess = false; settings.allowContentAccess = false
                webViewClient = object : WebViewClient() {
                    override fun shouldOverrideUrlLoading(view: WebView, request: android.webkit.WebResourceRequest): Boolean {
                        val host = request.url.host.orEmpty().lowercase()
                        val cookie = collectBilibiliWebCookie()
                        if (BilibiliWebSession.isAuthenticated(cookie)) {
                            view.stopLoading(); view.loadUrl("about:blank"); onSessionReady(cookie)
                            return true
                        }
                        val passportHost = host == "passport.bilibili.com"
                        val verificationHost = host.endsWith("geetest.com") || host.endsWith("biligame.com") || host.endsWith("hdslb.com")
                        return !(passportHost || verificationHost)
                    }

                    override fun onPageFinished(view: WebView, url: String) {
                        val cookie = collectBilibiliWebCookie()
                        if (BilibiliWebSession.isAuthenticated(cookie)) {
                            view.stopLoading(); view.loadUrl("about:blank"); onSessionReady(cookie)
                        }
                    }
                }
                loadUrl("https://passport.bilibili.com/login?from_spm_id=333.1007.top_bar.login")
            }
        },
        onRelease = { it.stopLoading(); it.clearHistory(); it.destroy() },
    )
}

@Composable
private fun StatusBanner(text: String, positive: Boolean) = Surface(
    shape = RoundedCornerShape(12.dp), color = if (positive) MaterialTheme.colorScheme.primaryContainer else MaterialTheme.colorScheme.surfaceContainer,
) { Row(Modifier.fillMaxWidth().padding(12.dp), verticalAlignment = Alignment.CenterVertically) { Icon(if (positive) Icons.Outlined.Sync else Icons.Outlined.Info, null, Modifier.size(18.dp), tint = MaterialTheme.colorScheme.primary); Spacer(Modifier.width(9.dp)); Text(text, style = MaterialTheme.typography.bodySmall) } }

@Composable
private fun AppSection(active: Boolean = false, content: @Composable ColumnScope.() -> Unit) {
    val borderColor by animateColorAsState(
        if (active) MaterialTheme.colorScheme.primary.copy(alpha = 0.62f) else MaterialTheme.colorScheme.outlineVariant,
        animationSpec = tween(320), label = "section-border",
    )
    val elevation by animateDpAsState(if (active) 3.dp else 0.dp, animationSpec = tween(320), label = "section-elevation")
    Surface(
        modifier = Modifier.fillMaxWidth().animateContentSize(tween(300)), shape = RoundedCornerShape(SectionRadius),
        color = MaterialTheme.colorScheme.surface,
        border = androidx.compose.foundation.BorderStroke(1.dp, borderColor),
        tonalElevation = elevation,
    ) { Column(Modifier.padding(18.dp), content = content) }
}

@Composable
private fun SectionHeader(title: String, subtitle: String, icon: androidx.compose.ui.graphics.vector.ImageVector) = Row(verticalAlignment = Alignment.CenterVertically) {
    Box(Modifier.width(64.dp), contentAlignment = Alignment.CenterStart) {
        Surface(modifier = Modifier.size(48.dp), shape = RoundedCornerShape(14.dp), color = MaterialTheme.colorScheme.primaryContainer) { Box(contentAlignment = Alignment.Center) { Icon(icon, null, Modifier.size(25.dp), tint = MaterialTheme.colorScheme.primary) } }
    }
    Spacer(Modifier.width(14.dp))
    Column(Modifier.weight(1f)) { Text(title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold); Text(subtitle, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 2, overflow = TextOverflow.Ellipsis) }
}

@Composable
private fun SettingChip(label: String, icon: androidx.compose.ui.graphics.vector.ImageVector, selected: Boolean, onClick: () -> Unit) = FilterChip(
    selected = selected, onClick = onClick, label = { Text(label) }, leadingIcon = { Icon(if (selected) Icons.Outlined.Check else icon, null, Modifier.size(18.dp)) }, shape = RoundedCornerShape(12.dp),
)

@Composable
private fun Metric(label: String, value: String, modifier: Modifier = Modifier) = Surface(modifier = modifier.height(68.dp), shape = RoundedCornerShape(12.dp), color = MaterialTheme.colorScheme.surfaceContainerLow) {
    Column(Modifier.fillMaxSize().padding(horizontal = 11.dp, vertical = 9.dp), verticalArrangement = Arrangement.Center) { Text(label, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1); Spacer(Modifier.height(3.dp)); Text(value, style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis) }
}

@Composable
private fun BrandMark(size: androidx.compose.ui.unit.Dp, muted: Boolean = false) = Surface(
    modifier = Modifier.size(size), shape = RoundedCornerShape(size / 3), color = if (muted) MaterialTheme.colorScheme.surfaceContainerHighest else MaterialTheme.colorScheme.primary,
) {
    Box(contentAlignment = Alignment.Center) {
        Surface(modifier = Modifier.size(size * 0.72f), shape = RoundedCornerShape(size / 4), color = if (muted) MaterialTheme.colorScheme.surface else Color.White) {
            Box(contentAlignment = Alignment.Center) {
                Icon(painterResource(io.github.autumnzen.bilidownloader.R.drawable.ic_app), "应用图标", Modifier.size(size * 0.52f), tint = if (muted) MaterialTheme.colorScheme.outline else Color.Unspecified)
            }
        }
    }
}

@Composable
private fun EmptyMessage(icon: androidx.compose.ui.graphics.vector.ImageVector, text: String) = Column(Modifier.fillMaxWidth().padding(vertical = 30.dp), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(10.dp)) { Icon(icon, null, Modifier.size(42.dp), tint = MaterialTheme.colorScheme.outline); Text(text, color = MaterialTheme.colorScheme.onSurfaceVariant) }

private fun qrBitmap(value: String): Bitmap {
    val matrix = QRCodeWriter().encode(value, BarcodeFormat.QR_CODE, 512, 512)
    val pixels = IntArray(512 * 512) { index -> if (matrix[index % 512, index / 512]) android.graphics.Color.BLACK else android.graphics.Color.WHITE }
    return Bitmap.createBitmap(512, 512, Bitmap.Config.ARGB_8888).apply { setPixels(pixels, 0, 512, 0, 0, 512, 512) }
}

private fun formatDuration(seconds: Long) = if (seconds <= 0) "-" else "%d:%02d".format(seconds / 60, seconds % 60)
private fun formatBytes(bytes: Long?): String = when { bytes == null || bytes <= 0 -> "-"; bytes >= 1L shl 30 -> "%.1f GB".format(bytes.toDouble() / (1L shl 30)); bytes >= 1L shl 20 -> "%.1f MB".format(bytes.toDouble() / (1L shl 20)); else -> "%.1f KB".format(bytes.toDouble() / (1L shl 10)) }
private fun formatFileTime(timestamp: Long) = SimpleDateFormat("MM-dd HH:mm", Locale.getDefault()).format(Date(timestamp))
private fun formatFullFileTime(timestamp: Long) = SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.getDefault()).format(Date(timestamp))
private fun fileKindLabel(kind: String) = when (kind) { "VIDEO" -> "视频"; "SUBTITLE" -> "字幕"; "TRANSCRIPT" -> "台本"; else -> "文件" }

private fun openDownloadedFile(context: Context, file: DownloadResultEntity) {
    val intent = Intent(Intent.ACTION_VIEW).apply {
        setDataAndType(Uri.parse(file.uri), file.mimeType)
        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
    }
    runCatching { context.startActivity(intent) }.onFailure {
        context.startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND).apply {
            type = file.mimeType
            putExtra(Intent.EXTRA_STREAM, Uri.parse(file.uri))
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }, "打开文件"))
    }
}

private fun shareDownloadedFile(context: Context, file: DownloadResultEntity) {
    val intent = Intent(Intent.ACTION_SEND).apply {
        type = file.mimeType
        putExtra(Intent.EXTRA_STREAM, Uri.parse(file.uri))
        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
    }
    context.startActivity(Intent.createChooser(intent, "分享 ${file.name}"))
}

private fun collectBilibiliWebCookie(): String {
    val manager = CookieManager.getInstance()
    manager.flush()
    return listOf("https://passport.bilibili.com", "https://www.bilibili.com", "https://api.bilibili.com")
        .mapNotNull(manager::getCookie)
        .flatMap { it.split(';') }
        .map(String::trim)
        .filter(String::isNotBlank)
        .distinctBy { it.substringBefore('=') }
        .joinToString("; ")
}

private fun resourceLabel(kind: ResourceKind) = when (kind) { ResourceKind.UGC -> "UGC 视频"; ResourceKind.PGC_EPISODE, ResourceKind.PGC_SEASON -> "影视 / 番剧"; ResourceKind.COURSE -> "课程"; ResourceKind.UNKNOWN -> "未知资源" }
private fun stageLabel(stage: TaskStage) = when (stage) { TaskStage.LOGIN -> "登录验证"; TaskStage.RESOLVE -> "视频解析"; TaskStage.VIDEO -> "视频下载"; TaskStage.AUDIO -> "音频下载"; TaskStage.VERIFY -> "文件校验"; TaskStage.MERGE -> "音视频合并"; TaskStage.SUBTITLE -> "字幕处理"; TaskStage.TRANSCRIPT -> "台本生成"; TaskStage.RESULT -> "结果输出" }
private fun statusLabel(status: TaskStatus) = when (status) { TaskStatus.IDLE -> "等待新任务"; TaskStatus.VALIDATING_LOGIN -> "正在验证登录"; TaskStatus.RESOLVING -> "正在解析"; TaskStatus.READY -> "准备就绪"; TaskStatus.DOWNLOADING -> "下载进行中"; TaskStatus.PAUSED -> "已暂停"; TaskStatus.MERGING -> "正在合并"; TaskStatus.SUBTITLES -> "正在处理字幕"; TaskStatus.TRANSCRIPT -> "正在生成台本"; TaskStatus.COMPLETED -> "任务完成"; TaskStatus.FAILED -> "任务失败"; TaskStatus.CANCELLED -> "已取消" }
