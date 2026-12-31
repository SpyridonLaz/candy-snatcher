import QtQuick
import QtQuick.Templates as T

// A slider. Click anywhere on it or drag; it grows when pointed at. `bubble(value)` gives the text above the pointer.
T.Slider {
    id: control
    property bool onVideo: false
    property var bubble: null
    property bool knob: false        // always shows its handle
    implicitWidth: 120
    implicitHeight: 24
    hoverEnabled: true
    live: true
    focusPolicy: Qt.TabFocus
    readonly property bool lively: hovered || pressed || visualFocus

    background: Item {
        Rectangle {
            id: groove
            anchors.verticalCenter: parent.verticalCenter
            width: parent.width
            height: control.lively ? 7 : 4
            radius: height / 2
            color: control.onVideo ? "#55ffffff" : Theme.line
            Behavior on height { NumberAnimation { duration: Theme.quick } }
            Rectangle {
                height: parent.height; radius: parent.radius
                width: Math.max(height, control.visualPosition * parent.width)
                visible: control.visualPosition > 0
                color: control.onVideo ? Theme.main : Theme.mainLine
            }
        }
    }
    handle: Rectangle {
        x: control.visualPosition * (control.width - width)
        anchors.verticalCenter: parent.verticalCenter
        width: 16; height: 16; radius: 8
        color: control.onVideo ? Theme.main : Theme.mainLine
        border.width: control.visualFocus ? 2 : 0
        border.color: control.onVideo ? Theme.glassInk : Theme.text
        scale: control.lively ? 1 : control.knob ? 0.8 : 0
        Behavior on scale { NumberAnimation { duration: Theme.quick } }
    }
    HoverHandler { id: pointer; cursorShape: Qt.PointingHandCursor }
    Rectangle {
        visible: control.bubble !== null && pointer.hovered && control.to > control.from
        readonly property real share: Math.min(1, Math.max(0, pointer.point.position.x / control.width))
        x: Math.min(control.width - width, Math.max(0, pointer.point.position.x - width / 2))
        y: -height - 2
        width: bubbleText.implicitWidth + Theme.l; height: 24; radius: 12
        color: Theme.glass
        Text {
            id: bubbleText
            anchors.centerIn: parent
            text: parent.visible ? control.bubble(control.from + parent.share * (control.to - control.from)) : ""
            color: Theme.glassInk; font.family: Theme.head; font.pixelSize: 13
        }
    }
}
