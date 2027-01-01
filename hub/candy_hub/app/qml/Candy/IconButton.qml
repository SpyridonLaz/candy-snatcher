import QtQuick
import QtQuick.Templates as T

// A button with only an icon. `text` is its name: the tooltip, and what a screen reader says.
T.AbstractButton {
    id: button
    property string glyph
    property string keys             // the shortcut, shown in the tooltip
    property int side: Theme.control
    property bool onVideo: false     // light on glass
    property bool main: false        // the one that matters most
    property bool busy: false        // its menu is open, so no tooltip
    implicitWidth: side
    implicitHeight: side
    hoverEnabled: true
    focusPolicy: Qt.TabFocus
    opacity: enabled ? 1 : 0.35
    Accessible.name: text
    scale: pressed ? 0.92 : 1
    Behavior on scale { NumberAnimation { duration: Theme.quick } }

    contentItem: Text {
        text: button.glyph
        font.family: Theme.icons
        font.pixelSize: Math.round(button.side * 0.45)
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        color: button.main ? Theme.mainInk : button.checked ? (button.onVideo ? Theme.main : Theme.mainLine)
                           : button.onVideo ? Theme.glassInk : Theme.text
    }
    background: Rectangle {
        radius: Theme.round
        color: button.main ? (button.hovered ? Theme.mainHover : Theme.main)
             : button.hovered ? (button.onVideo ? Theme.glassHover : Theme.hover) : "transparent"
        border.width: button.visualFocus && !button.main ? 2 : 0
        border.color: button.onVideo ? Theme.glassInk : Theme.mainLine
        Behavior on color { ColorAnimation { duration: Theme.quick } }
        Rectangle { anchors { fill: parent; margins: 3 } visible: button.main && button.visualFocus; color: "transparent"; border.width: 2; border.color: Theme.mainInk }
    }
    HoverHandler { cursorShape: Qt.PointingHandCursor }
    Tip { visible: button.hovered && !button.pressed && !button.busy; text: button.keys ? `${button.text} (${button.keys})` : button.text }
}
