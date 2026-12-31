import QtQuick
import QtQuick.Templates as T

// A button with words.
T.Button {
    id: button
    property string glyph
    property bool main: false
    property bool quiet: false   // no fill until pointed at
    implicitHeight: Theme.control
    implicitWidth: contentItem.implicitWidth + leftPadding + rightPadding
    leftPadding: Theme.l; rightPadding: Theme.l
    hoverEnabled: true
    focusPolicy: Qt.TabFocus
    opacity: enabled ? 1 : 0.45
    scale: pressed ? 0.97 : 1
    Behavior on scale { NumberAnimation { duration: Theme.quick } }

    contentItem: Row {
        spacing: Theme.s
        readonly property color ink: button.main ? Theme.mainInk : Theme.text
        Text {
            visible: button.glyph !== ""
            anchors.verticalCenter: parent.verticalCenter
            text: button.glyph; font.family: Theme.icons; font.pixelSize: 15; color: parent.ink
        }
        Label {
            anchors.verticalCenter: parent.verticalCenter
            text: button.text; strong: true; wrapMode: Text.NoWrap; color: parent.ink
        }
    }
    background: Rectangle {
        radius: height / 2
        color: button.main ? (button.hovered ? Theme.mainHover : Theme.main)
             : button.hovered ? Theme.fillHover : button.quiet ? "transparent" : Theme.fill
        border.width: button.visualFocus ? 2 : 0
        border.color: button.main ? Theme.text : Theme.mainLine
        Behavior on color { ColorAnimation { duration: Theme.quick } }
    }
    HoverHandler { cursorShape: Qt.PointingHandCursor }
}
