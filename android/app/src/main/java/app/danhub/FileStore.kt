package app.danhub

import android.content.ContentValues
import android.content.Context
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import android.webkit.MimeTypeMap
import java.io.File
import java.io.FileInputStream
import java.io.InputStream

/**
 * Arquivos recebidos do Hub ficam em Downloads/DanHub (Android 10+) ou na pasta
 * do app (Android 9 ou anterior), sem pedir permissão de armazenamento.
 */
class FileStore(private val ctx: Context) {
    data class Item(val name: String, val size: Long, val modified: Long, val uri: Uri)

    private fun legacyDir(): File =
        File(ctx.getExternalFilesDir(null) ?: ctx.filesDir, "DanHub").apply { mkdirs() }

    fun locationLabel(): String =
        if (Build.VERSION.SDK_INT >= 29) "Downloads/DanHub" else legacyDir().absolutePath

    fun mime(name: String): String {
        val ext = name.substringAfterLast('.', "").lowercase()
        return MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext) ?: "application/octet-stream"
    }

    /** Publica um arquivo temporário já completo e devolve a Uri final. */
    fun publish(tmp: File, name: String): Uri {
        if (Build.VERSION.SDK_INT >= 29) {
            val values = ContentValues().apply {
                put(MediaStore.MediaColumns.DISPLAY_NAME, name)
                put(MediaStore.MediaColumns.MIME_TYPE, mime(name))
                put(MediaStore.MediaColumns.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/DanHub")
                put(MediaStore.MediaColumns.IS_PENDING, 1)
            }
            val resolver = ctx.contentResolver
            val uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                ?: throw IllegalStateException("Não foi possível criar o arquivo em Downloads")
            resolver.openOutputStream(uri)!!.use { out -> FileInputStream(tmp).use { it.copyTo(out, 256 * 1024) } }
            values.clear()
            values.put(MediaStore.MediaColumns.IS_PENDING, 0)
            resolver.update(uri, values, null, null)
            tmp.delete()
            return uri
        }
        var dest = File(legacyDir(), name)
        var i = 1
        val stem = name.substringBeforeLast('.')
        val ext = name.substringAfterLast('.', "")
        while (dest.exists()) {
            dest = File(legacyDir(), if (ext.isEmpty()) "$stem ($i)" else "$stem ($i).$ext")
            i++
        }
        if (!tmp.renameTo(dest)) {
            tmp.copyTo(dest, overwrite = true)
            tmp.delete()
        }
        return Uri.fromFile(dest)
    }

    fun list(): List<Item> {
        val out = ArrayList<Item>()
        if (Build.VERSION.SDK_INT >= 29) {
            val proj = arrayOf(MediaStore.MediaColumns._ID, MediaStore.MediaColumns.DISPLAY_NAME,
                MediaStore.MediaColumns.SIZE, MediaStore.MediaColumns.DATE_MODIFIED)
            ctx.contentResolver.query(MediaStore.Downloads.EXTERNAL_CONTENT_URI, proj,
                MediaStore.MediaColumns.RELATIVE_PATH + " LIKE ?", arrayOf(Environment.DIRECTORY_DOWNLOADS + "/DanHub%"),
                MediaStore.MediaColumns.DATE_MODIFIED + " DESC")?.use { c ->
                while (c.moveToNext()) {
                    val id = c.getLong(0)
                    out.add(Item(c.getString(1), c.getLong(2), c.getLong(3) * 1000,
                        Uri.withAppendedPath(MediaStore.Downloads.EXTERNAL_CONTENT_URI, id.toString())))
                }
            }
        } else {
            legacyDir().listFiles()?.filter { it.isFile && !it.name.startsWith(".") }
                ?.sortedByDescending { it.lastModified() }
                ?.forEach { out.add(Item(it.name, it.length(), it.lastModified(), Uri.fromFile(it))) }
        }
        return out
    }

    fun open(name: String): Pair<InputStream, Long>? {
        val item = list().firstOrNull { it.name == name } ?: return null
        val stream = ctx.contentResolver.openInputStream(item.uri) ?: return null
        return stream to item.size
    }
}
