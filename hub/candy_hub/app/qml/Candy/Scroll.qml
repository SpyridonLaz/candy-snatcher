import QtQuick
import QtQuick.Templates as T

T.ScrollBar {
    id: bar
    implicitWidth: 14
    padding: 3
    hoverEnabled: true
    minimumSize: 0.06
    visible: size < 1
    contentItem: Rectangle {
        implicitWidth: 8
        radius: Theme.round
        color: bar.pressed || bar.hovered ? Theme.soft : Theme.line
        Behavior on color { ColorAnimation { duration: Theme.quick } }
    }
}
