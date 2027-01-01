import QtQuick
import QtQuick.Templates as T

// One line in a menu.
T.MenuItem {
    id: choice
    property string glyph
    implicitHeight: visible ? Theme.control : 0
    implicitWidth: words.implicitWidth + leftPadding + rightPadding
    leftPadding: 40; rightPadding: Theme.l
    hoverEnabled: true
    opacity: enabled ? 1 : 0.45
    contentItem: Label { id: words; text: choice.text; wrapMode: Text.NoWrap; verticalAlignment: Text.AlignVCenter }
    indicator: Text {
        x: 13; anchors.verticalCenter: parent.verticalCenter
        text: choice.checkable ? (choice.checked ? "\ue73e" : "") : choice.glyph
        font.family: Theme.icons; font.pixelSize: 15; color: choice.checkable ? Theme.mainLine : Theme.soft
    }
    background: Rectangle { radius: Theme.round; color: choice.highlighted || choice.hovered ? Theme.hover : "transparent" }
}
