import QtQuick
import QtQuick.Templates as T

T.Switch {
    id: control
    implicitWidth: 46
    implicitHeight: 26
    hoverEnabled: true
    focusPolicy: Qt.TabFocus
    Accessible.name: text
    indicator: Rectangle {
        width: 46; height: 26; radius: 13
        color: control.checked ? Theme.main : control.hovered ? Theme.hover : Theme.line
        border.width: control.visualFocus ? 2 : 0
        border.color: Theme.text
        Behavior on color { ColorAnimation { duration: Theme.quick } }
        Rectangle {
            x: control.checked ? parent.width - width - 4 : 4
            anchors.verticalCenter: parent.verticalCenter
            width: 18; height: 18; radius: 9
            color: control.checked ? Theme.mainInk : Theme.text
            Behavior on x { NumberAnimation { duration: Theme.quick; easing.type: Easing.OutCubic } }
        }
    }
    HoverHandler { cursorShape: Qt.PointingHandCursor }
}
