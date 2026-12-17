package app.danhub

import android.app.Activity
import android.content.Intent
import android.graphics.BitmapFactory
import android.media.MediaPlayer
import android.net.Uri
import android.os.Bundle
import android.view.Gravity
import android.view.KeyEvent
import android.view.WindowManager
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.MediaController
import android.widget.TextView
import android.widget.VideoView

/** Abre na tela o que o Hub enviou: vídeo, foto ou música. Outros tipos vão para o app do sistema. */
class PlayerActivity : Activity() {
    private var video: VideoView? = null
    private var audio: MediaPlayer? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        val uri = intent.data ?: return finish()
        val name = intent.getStringExtra("name") ?: uri.lastPathSegment ?: "arquivo"
        val mime = FileStore(this).mime(name)
        val root = FrameLayout(this).apply { setBackgroundColor(0xFF000000.toInt()) }
        setContentView(root)
        when {
            mime.startsWith("video/") -> playVideo(root, uri)
            mime.startsWith("image/") -> showImage(root, uri)
            mime.startsWith("audio/") -> playAudio(root, uri, name)
            else -> {
                openExternal(uri, mime)
                finish()
            }
        }
    }

    private fun playVideo(root: FrameLayout, uri: Uri) {
        val v = VideoView(this)
        root.addView(v, FrameLayout.LayoutParams(-1, -1, Gravity.CENTER))
        val mc = MediaController(this)
        mc.setAnchorView(v)
        v.setMediaController(mc)
        v.setVideoURI(uri)
        v.setOnPreparedListener { v.start() }
        v.setOnCompletionListener { finish() }
        v.setOnErrorListener { _, _, _ ->
            openExternal(uri, "video/*"); finish(); true
        }
        video = v
    }

    private fun showImage(root: FrameLayout, uri: Uri) {
        val iv = ImageView(this).apply { scaleType = ImageView.ScaleType.FIT_CENTER }
        root.addView(iv, FrameLayout.LayoutParams(-1, -1))
        try {
            // reduz fotos grandes para não estourar a memória da TV Box
            val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
            contentResolver.openInputStream(uri)?.use { BitmapFactory.decodeStream(it, null, bounds) }
            val target = maxOf(resources.displayMetrics.widthPixels, resources.displayMetrics.heightPixels)
            var sample = 1
            while (maxOf(bounds.outWidth, bounds.outHeight) / (sample * 2) >= target) sample *= 2
            val opts = BitmapFactory.Options().apply { inSampleSize = sample }
            contentResolver.openInputStream(uri)?.use { iv.setImageBitmap(BitmapFactory.decodeStream(it, null, opts)) }
        } catch (_: Exception) {
            openExternal(uri, "image/*"); finish()
        }
    }

    private fun playAudio(root: FrameLayout, uri: Uri, name: String) {
        root.addView(TextView(this).apply {
            text = "♪  $name\n\nOK: pausar/continuar  ·  Voltar: sair"
            setTextColor(Ui.TEXT)
            textSize = 22f
            gravity = Gravity.CENTER
        }, FrameLayout.LayoutParams(-1, -1))
        audio = MediaPlayer().apply {
            setDataSource(this@PlayerActivity, uri)
            setOnPreparedListener { it.start() }
            setOnCompletionListener { finish() }
            prepareAsync()
        }
    }

    private fun openExternal(uri: Uri, mime: String) {
        runCatching {
            startActivity(Intent(Intent.ACTION_VIEW).setDataAndType(uri, mime).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION))
        }
    }

    override fun onKeyDown(keyCode: Int, event: KeyEvent?): Boolean {
        val toggle = keyCode == KeyEvent.KEYCODE_DPAD_CENTER || keyCode == KeyEvent.KEYCODE_ENTER ||
            keyCode == KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE
        if (toggle) {
            video?.let { if (it.isPlaying) it.pause() else it.start(); return true }
            audio?.let { if (it.isPlaying) it.pause() else it.start(); return true }
        }
        return super.onKeyDown(keyCode, event)
    }

    override fun onDestroy() {
        audio?.release()
        video?.stopPlayback()
        super.onDestroy()
    }
}
