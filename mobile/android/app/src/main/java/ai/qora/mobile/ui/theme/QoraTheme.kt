package ai.qora.mobile.ui.theme

import ai.qora.mobile.data.storage.AppearanceMode
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp

@Immutable
data class QoraColors(
    val isDark: Boolean,
    val background: Color,
    val surface: Color,
    val surfaceElevated: Color,
    val border: Color,
    val textPrimary: Color,
    val textSecondary: Color,
    val textTertiary: Color,
    val gold: Color,
    val goldContainer: Color,
    val green: Color,
    val greenContainer: Color,
    val red: Color,
    val redContainer: Color,
    val purple: Color,
    val purpleContainer: Color,
    val warning: Color,
    val warningContainer: Color,
)

val DarkQoraColors = QoraColors(
    isDark = true,
    background = Color(0xFF0B0E11),
    surface = Color(0xFF14181D),
    surfaceElevated = Color(0xFF1C2127),
    border = Color(0xFF262C34),
    textPrimary = Color(0xFFEAECEF),
    textSecondary = Color(0xFF9EA7B3),
    textTertiary = Color(0xFF6E7681),
    gold = Color(0xFFE0B03A),
    goldContainer = Color(0x26E0B03A),
    green = Color(0xFF0ECB81),
    greenContainer = Color(0x240ECB81),
    red = Color(0xFFF8667A),
    redContainer = Color(0x24F8667A),
    purple = Color(0xFFAB90F9),
    purpleContainer = Color(0x24AB90F9),
    warning = Color(0xFFE0B03A),
    warningContainer = Color(0x29E0B03A),
)

val LightQoraColors = QoraColors(
    isDark = false,
    background = Color(0xFFF4F6F9),
    surface = Color(0xFFFFFFFF),
    surfaceElevated = Color(0xFFEBEEF3),
    border = Color(0xFFD6DCE5),
    textPrimary = Color(0xFF14181D),
    textSecondary = Color(0xFF4F5966),
    textTertiary = Color(0xFF6E7781),
    gold = Color(0xFFB5820E),
    goldContainer = Color(0x1FB5820E),
    green = Color(0xFF048857),
    greenContainer = Color(0x1C048857),
    red = Color(0xFFD1324B),
    redContainer = Color(0x1CD1324B),
    purple = Color(0xFF6E4ED6),
    purpleContainer = Color(0x1C6E4ED6),
    warning = Color(0xFFB57600),
    warningContainer = Color(0x22B57600),
)

val LocalQoraColors = staticCompositionLocalOf { DarkQoraColors }

private val QoraDarkMaterialScheme = darkColorScheme(
    primary = DarkQoraColors.gold,
    onPrimary = Color(0xFF14181D),
    primaryContainer = DarkQoraColors.goldContainer,
    onPrimaryContainer = DarkQoraColors.gold,
    secondary = DarkQoraColors.purple,
    onSecondary = Color(0xFF14181D),
    secondaryContainer = DarkQoraColors.purpleContainer,
    onSecondaryContainer = DarkQoraColors.purple,
    tertiary = DarkQoraColors.green,
    onTertiary = Color(0xFF0B0E11),
    background = DarkQoraColors.background,
    onBackground = DarkQoraColors.textPrimary,
    surface = DarkQoraColors.surface,
    onSurface = DarkQoraColors.textPrimary,
    surfaceVariant = DarkQoraColors.surfaceElevated,
    onSurfaceVariant = DarkQoraColors.textSecondary,
    outline = DarkQoraColors.border,
    outlineVariant = DarkQoraColors.border,
    error = DarkQoraColors.red,
    onError = Color(0xFF0B0E11),
)

private val QoraLightMaterialScheme = lightColorScheme(
    primary = LightQoraColors.gold,
    onPrimary = Color.White,
    primaryContainer = LightQoraColors.goldContainer,
    onPrimaryContainer = LightQoraColors.gold,
    secondary = LightQoraColors.purple,
    onSecondary = Color.White,
    secondaryContainer = LightQoraColors.purpleContainer,
    onSecondaryContainer = LightQoraColors.purple,
    tertiary = LightQoraColors.green,
    onTertiary = Color.White,
    background = LightQoraColors.background,
    onBackground = LightQoraColors.textPrimary,
    surface = LightQoraColors.surface,
    onSurface = LightQoraColors.textPrimary,
    surfaceVariant = LightQoraColors.surfaceElevated,
    onSurfaceVariant = LightQoraColors.textSecondary,
    outline = LightQoraColors.border,
    outlineVariant = LightQoraColors.border,
    error = LightQoraColors.red,
    onError = Color.White,
)

private val QoraTypography = Typography(
    headlineSmall = TextStyle(
        fontSize = 22.sp,
        lineHeight = 28.sp,
        fontWeight = FontWeight.SemiBold,
        letterSpacing = (-0.2).sp,
    ),
    titleLarge = TextStyle(
        fontSize = 18.sp,
        lineHeight = 24.sp,
        fontWeight = FontWeight.SemiBold,
    ),
    titleMedium = TextStyle(
        fontSize = 15.sp,
        lineHeight = 21.sp,
        fontWeight = FontWeight.SemiBold,
    ),
    titleSmall = TextStyle(
        fontSize = 13.sp,
        lineHeight = 18.sp,
        fontWeight = FontWeight.Medium,
    ),
    bodyMedium = TextStyle(
        fontSize = 14.sp,
        lineHeight = 20.sp,
        fontWeight = FontWeight.Normal,
    ),
    bodySmall = TextStyle(
        fontSize = 12.sp,
        lineHeight = 16.sp,
        fontWeight = FontWeight.Normal,
    ),
    labelMedium = TextStyle(
        fontSize = 11.sp,
        lineHeight = 14.sp,
        fontWeight = FontWeight.Medium,
        letterSpacing = 0.2.sp,
    ),
    labelSmall = TextStyle(
        fontSize = 10.sp,
        lineHeight = 13.sp,
        fontWeight = FontWeight.Medium,
    ),
)

object QoraTheme {
    val colors: QoraColors
        @Composable get() = LocalQoraColors.current

    fun monoTabular(
        fontSize: androidx.compose.ui.unit.TextUnit = 14.sp,
        fontWeight: FontWeight = FontWeight.Medium,
        color: Color = Color.Unspecified,
    ): TextStyle = TextStyle(
        fontFamily = FontFamily.Monospace,
        fontFeatureSettings = "tnum",
        fontSize = fontSize,
        fontWeight = fontWeight,
        color = color,
    )
}

@Composable
fun QoraTheme(
    appearanceMode: AppearanceMode = AppearanceMode.DARK,
    content: @Composable () -> Unit,
) {
    val useDark = when (appearanceMode) {
        AppearanceMode.SYSTEM -> isSystemInDarkTheme()
        AppearanceMode.DARK -> true
        AppearanceMode.LIGHT -> false
    }
    val qoraColors = if (useDark) DarkQoraColors else LightQoraColors
    val materialScheme = if (useDark) QoraDarkMaterialScheme else QoraLightMaterialScheme

    CompositionLocalProvider(LocalQoraColors provides qoraColors) {
        MaterialTheme(
            colorScheme = materialScheme,
            typography = QoraTypography,
            content = content,
        )
    }
}
