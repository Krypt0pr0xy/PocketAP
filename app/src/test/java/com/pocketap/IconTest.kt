package com.pocketap

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.github.takahirom.roborazzi.captureRoboImage
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

/** Renders the launcher icon (as a round mask) so it can be checked next to the other Pocket apps. */
@RunWith(AndroidJUnit4::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [34], qualifiers = "xxhdpi")
class IconTest {
    @get:Rule val rule = createComposeRule()

    @Test fun launcherIcon() {
        rule.setContent {
            Box(Modifier.size(108.dp).clip(CircleShape).background(Color(0xFF0E1116))) {
                Image(painterResource(R.drawable.ic_launcher_fg), null, Modifier.size(108.dp))
            }
        }
        rule.onRoot().captureRoboImage("icon_launcher.png")
    }
}
