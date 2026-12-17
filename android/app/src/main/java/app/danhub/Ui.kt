package app.danhub

import android.app.Activity
import android.content.Context
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.StateListDrawable
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView

/** Pequeno kit visual (tema escuro Dan Hub) para telas montadas em código, sem bibliotecas. */
object Ui {
    val BG = Color.parseColor("#070B14")
    val PANEL = Color.parseColor("#0C1322")
    val LINE = Color.parseColor("#1B2741")
    val TEXT = Color.parseColor("#E6EDF7")
    val MUTED = Color.parseColor("#8797B2")
    val ACCENT = Color.parseColor("#22D3EE")
    val ACCENT2 = Color.parseColor("#818CF8")
    val OK = Color.parseColor("#34D399")
    val WARN = Color.parseColor("#FBBF24")
    val BAD = Color.parseColor("#F87171")

    fun dp(c: Context, v: Int): Int =
        TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v.toFloat(), c.resources.displayMetrics).toInt()

    fun rounded(c: Context, color: Int, stroke: Int = 0, radius: Int = 14): GradientDrawable =
        GradientDrawable().apply {
            setColor(color)
            cornerRadius = dp(c, radius).toFloat()
            if (stroke != 0) setStroke(dp(c, 1), stroke)
        }

    /** Raiz rolável com coluna centralizada (boa em celular e TV). */
    fun page(a: Activity): LinearLayout {
        val scroll = ScrollView(a).apply { setBackgroundColor(BG); isFillViewport = true }
        val col = LinearLayout(a).apply {
            orientation = LinearLayout.VERTICAL
            val p = dp(a, 22)
            setPadding(p, p, p, p)
        }
        val wrap = LinearLayout(a).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            addView(col, LinearLayout.LayoutParams(minOf(dp(a, 560), a.resources.displayMetrics.widthPixels),
                LinearLayout.LayoutParams.WRAP_CONTENT))
        }
        scroll.addView(wrap)
        a.setContentView(scroll)
        a.window.statusBarColor = BG
        a.window.navigationBarColor = BG
        return col
    }

    fun title(c: Context, text: String, size: Float = 24f, color: Int = TEXT) = TextView(c).apply {
        this.text = text
        setTextColor(color)
        textSize = size
        typeface = Typeface.DEFAULT_BOLD
        setPadding(0, dp(c, 6), 0, dp(c, 4))
    }

    fun text(c: Context, text: String, color: Int = MUTED, size: Float = 15f) = TextView(c).apply {
        this.text = text
        setTextColor(color)
        textSize = size
        setLineSpacing(0f, 1.15f)
        setPadding(0, dp(c, 4), 0, dp(c, 4))
    }

    fun button(c: Context, label: String, primary: Boolean = false, onClick: () -> Unit): Button = Button(c).apply {
        text = label
        isAllCaps = false
        textSize = 16f
        setTextColor(if (primary) Color.parseColor("#04121A") else TEXT)
        val normal = rounded(c, if (primary) ACCENT else PANEL, if (primary) 0 else LINE)
        // foco bem visível para o controle remoto da TV
        val focused = rounded(c, if (primary) Color.parseColor("#67E8F9") else Color.parseColor("#16213A"), ACCENT).apply {
            setStroke(dp(c, 3), ACCENT)
        }
        background = StateListDrawable().apply {
            addState(intArrayOf(android.R.attr.state_focused), focused)
            addState(intArrayOf(android.R.attr.state_pressed), focused)
            addState(intArrayOf(), normal)
        }
        isFocusable = true
        stateListAnimator = null
        minHeight = dp(c, 56)
        setOnClickListener { onClick() }
        layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
            .apply { topMargin = dp(c, 10) }
    }

    fun card(c: Context): LinearLayout = LinearLayout(c).apply {
        orientation = LinearLayout.VERTICAL
        background = rounded(c, PANEL, LINE)
        val p = dp(c, 16)
        setPadding(p, p, p, p)
        layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
            .apply { topMargin = dp(c, 12) }
    }

    fun spacer(c: Context, h: Int) = View(c).apply {
        layoutParams = LinearLayout.LayoutParams(1, dp(c, h))
    }
}
