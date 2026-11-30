package com.example.mix_id_client

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.MediaStore
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import java.io.File

class MainActivity : FlutterActivity() {
    private var shareChannel: MethodChannel? = null
    private var pendingShare: Map<String, Any>? = null

    private var discoveryListener: NsdManager.DiscoveryListener? = null
    private var discoveryResult: MethodChannel.Result? = null
    private val discovered = mutableListOf<Map<String, Any>>()
    private val mainHandler = Handler(Looper.getMainLooper())

    private var permissionResult: MethodChannel.Result? = null
    private val mediaPermissions: Array<String>
        get() = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            arrayOf(Manifest.permission.READ_MEDIA_AUDIO, Manifest.permission.READ_MEDIA_VIDEO)
        } else {
            arrayOf(Manifest.permission.READ_EXTERNAL_STORAGE)
        }

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)

        shareChannel = MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "mix_id/share")
        shareChannel?.setMethodCallHandler { call, result ->
            when (call.method) {
                "getInitialShare" -> {
                    val share = pendingShare ?: extractShare(intent)
                    pendingShare = null
                    result.success(share)
                }
                else -> result.notImplemented()
            }
        }
        handleShareIntent(intent, notify = false)

        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "mix_id/discovery")
            .setMethodCallHandler { call, result ->
                when (call.method) {
                    "discover" -> discoverEngine(result)
                    "stop" -> {
                        stopDiscovery()
                        result.success(null)
                    }
                    else -> result.notImplemented()
                }
            }

        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "mix_id/media")
            .setMethodCallHandler { call, result ->
                when (call.method) {
                    "hasPermission" -> result.success(hasMediaPermission())
                    "requestPermission" -> requestMediaPermission(result)
                    "scan" -> {
                        if (!hasMediaPermission()) {
                            result.error("permission_denied", "Grant media access first.", null)
                        } else {
                            result.success(queryMediaStore())
                        }
                    }
                    else -> result.notImplemented()
                }
            }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleShareIntent(intent, notify = true)
    }

    private fun handleShareIntent(intent: Intent?, notify: Boolean) {
        if (intent == null) return
        val share = extractShare(intent) ?: return
        pendingShare = share
        if (notify) {
            shareChannel?.invokeMethod("onShare", share)
        }
    }

    private fun extractShare(intent: Intent?): Map<String, Any>? {
        if (intent == null) return null
        return when (intent.action) {
            Intent.ACTION_SEND -> {
                val uri = intent.getParcelableExtra<Uri>(Intent.EXTRA_STREAM)
                if (uri != null) {
                    val copied = copyToCache(uri) ?: return null
                    mapOf(
                        "kind" to "file",
                        "value" to copied.absolutePath,
                        "name" to (intent.getStringExtra(Intent.EXTRA_TITLE) ?: copied.name),
                    )
                } else {
                    val text = intent.getStringExtra(Intent.EXTRA_TEXT) ?: return null
                    mapOf("kind" to "text", "value" to text)
                }
            }
            Intent.ACTION_SEND_MULTIPLE -> {
                val uris = intent.getParcelableArrayListExtra<Uri>(Intent.EXTRA_STREAM) ?: return null
                val files = uris.mapNotNull { copyToCache(it)?.absolutePath }
                if (files.isEmpty()) null else mapOf("kind" to "files", "files" to files)
            }
            Intent.ACTION_VIEW -> {
                val uri = intent.data ?: return null
                val copied = copyToCache(uri) ?: return null
                mapOf("kind" to "file", "value" to copied.absolutePath, "name" to copied.name)
            }
            else -> null
        }
    }

    private fun copyToCache(uri: Uri): File? {
        if (uri.scheme == "file") {
            return uri.path?.let { File(it) }
        }
        return try {
            val name = queryDisplayName(uri) ?: "shared_${System.currentTimeMillis()}"
            val safe = name.replace(Regex("[^A-Za-z0-9._ -]"), "_")
            val dir = File(cacheDir, "shared").apply { mkdirs() }
            val out = File(dir, safe)
            contentResolver.openInputStream(uri)?.use { input ->
                out.outputStream().use { output -> input.copyTo(output) }
            }
            if (out.exists() && out.length() > 0) out else null
        } catch (_: Exception) {
            null
        }
    }

    private fun queryDisplayName(uri: Uri): String? {
        return try {
            contentResolver.query(uri, arrayOf(MediaStore.MediaColumns.DISPLAY_NAME), null, null, null)
                ?.use { cursor ->
                    if (cursor.moveToFirst()) cursor.getString(0) else null
                }
        } catch (_: Exception) {
            null
        }
    }

    // --- mDNS / NSD discovery -------------------------------------------------

    private fun discoverEngine(result: MethodChannel.Result) {
        stopDiscovery()
        discovered.clear()
        discoveryResult = result
        val nsd = getSystemService(NSD_SERVICE) as NsdManager
        val listener = object : NsdManager.DiscoveryListener {
            override fun onDiscoveryStarted(serviceType: String) {}
            override fun onStartDiscoveryFailed(serviceType: String, errorCode: Int) {
                finishDiscovery(error = "Discovery failed ($errorCode)")
            }
            override fun onStopDiscoveryFailed(serviceType: String, errorCode: Int) {}
            override fun onDiscoveryStopped(serviceType: String) {}
            override fun onServiceFound(serviceInfo: NsdServiceInfo) {
                if (serviceInfo.serviceType.startsWith("_mixid._tcp")) {
                    resolveService(serviceInfo)
                }
            }
            override fun onServiceLost(serviceInfo: NsdServiceInfo) {}
        }
        discoveryListener = listener
        try {
            nsd.discoverServices("_mixid._tcp.", NsdManager.PROTOCOL_DNS_SD, listener)
        } catch (e: Exception) {
            finishDiscovery(error = e.message)
            return
        }
        mainHandler.postDelayed({ finishDiscovery() }, 4500)
    }

    private fun resolveService(serviceInfo: NsdServiceInfo) {
        val nsd = getSystemService(NSD_SERVICE) as NsdManager
        try {
            nsd.resolveService(serviceInfo, object : NsdManager.ResolveListener {
                override fun onResolveFailed(serviceInfo: NsdServiceInfo, errorCode: Int) {}
                override fun onServiceResolved(resolved: NsdServiceInfo) {
                    val host = resolved.host?.hostAddress ?: return
                    discovered.add(
                        mapOf(
                            "name" to resolved.serviceName,
                            "host" to host,
                            "port" to resolved.port,
                        ),
                    )
                }
            })
        } catch (_: Exception) {
        }
    }

    private fun stopDiscovery() {
        val listener = discoveryListener ?: return
        discoveryListener = null
        try {
            (getSystemService(NSD_SERVICE) as NsdManager).stopServiceDiscovery(listener)
        } catch (_: Exception) {
        }
    }

    private fun finishDiscovery(error: String? = null) {
        val result = discoveryResult ?: return
        discoveryResult = null
        mainHandler.removeCallbacksAndMessages(null)
        stopDiscovery()
        if (error != null && discovered.isEmpty()) {
            result.error("discovery_failed", error, null)
        } else {
            result.success(discovered.toList())
        }
    }

    // --- MediaStore -----------------------------------------------------------

    private fun hasMediaPermission(): Boolean =
        mediaPermissions.all { checkSelfPermission(it) == PackageManager.PERMISSION_GRANTED }

    private fun requestMediaPermission(result: MethodChannel.Result) {
        if (hasMediaPermission()) {
            result.success(true)
            return
        }
        if (permissionResult != null) {
            result.error("busy", "Another permission request is already open.", null)
            return
        }
        permissionResult = result
        requestPermissions(mediaPermissions, MEDIA_PERMISSION_REQUEST)
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray,
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == MEDIA_PERMISSION_REQUEST) {
            val result = permissionResult
            permissionResult = null
            result?.success(grantResults.isNotEmpty() && grantResults.all { it == PackageManager.PERMISSION_GRANTED })
        }
    }

    private fun queryMediaStore(): List<Map<String, Any>> {
        val items = mutableListOf<Map<String, Any>>()
        val collections = listOf(
            MediaStore.Audio.Media.EXTERNAL_CONTENT_URI,
            MediaStore.Video.Media.EXTERNAL_CONTENT_URI,
        )
        val projection = arrayOf(
            MediaStore.MediaColumns._ID,
            MediaStore.MediaColumns.DISPLAY_NAME,
            MediaStore.MediaColumns.DATA,
            MediaStore.MediaColumns.SIZE,
            MediaStore.MediaColumns.MIME_TYPE,
        )
        for (collection in collections) {
            try {
                contentResolver.query(collection, projection, null, null, "${MediaStore.MediaColumns.SIZE} DESC")?.use { cursor ->
                    val idCol = cursor.getColumnIndexOrThrow(MediaStore.MediaColumns._ID)
                    val nameCol = cursor.getColumnIndexOrThrow(MediaStore.MediaColumns.DISPLAY_NAME)
                    val dataCol = cursor.getColumnIndex(MediaStore.MediaColumns.DATA)
                    val sizeCol = cursor.getColumnIndexOrThrow(MediaStore.MediaColumns.SIZE)
                    val mimeCol = cursor.getColumnIndexOrThrow(MediaStore.MediaColumns.MIME_TYPE)
                    while (cursor.moveToNext() && items.size < 1000) {
                        val id = cursor.getLong(idCol)
                        val path = if (dataCol >= 0) cursor.getString(dataCol) else null
                        items.add(
                            mapOf(
                                "uri" to Uri.withAppendedPath(collection, id.toString()).toString(),
                                "path" to (path ?: ""),
                                "name" to (cursor.getString(nameCol) ?: ""),
                                "size" to cursor.getLong(sizeCol),
                                "mime" to (cursor.getString(mimeCol) ?: ""),
                            ),
                        )
                    }
                }
            } catch (_: Exception) {
            }
        }
        return items
    }

    companion object {
        private const val MEDIA_PERMISSION_REQUEST = 4401
    }
}
