import QtQuick
import QtQuick.Templates as T

// A place in the sidebar: an icon or a candy, a name and a count.
T.AbstractButton {
    id: place
    property string glyph
    property color candy: "transparent"
    property int count: -1
    property bool alert: false
    implicitHeight: 38
    hoverEnabled: true
    focusPolicy: Qt.TabFocus
    checkable: false
    Accessible.role: Accessible.Button
    Accessible.name: count >= 0 ? `${text}, ${count}` : text

    contentItem: Item {
        Text {
            visible: place.glyph !== ""
            x: 12; anchors.verticalCenter: parent.verticalCenter
            text: place.glyph; font.family: Theme.icons; font.pixelSize: 16; color: Theme.text
        }
        Rectangle {   // the collection's candy
            visible: place.glyph === ""
            x: 13; anchors.verticalCenter: parent.verticalCenter
            width: 14; height: 14; radius: 5; color: place.candy
        }
        Label {
            id: name
            anchors { left: parent.left; leftMargin: 40; right: number.left; rightMargin: Theme.s; verticalCenter: parent.verticalCenter }
            text: place.text; strong: place.checked; elide: Text.ElideRight; wrapMode: Text.NoWrap
        }
        Text {
            id: number
            anchors { right: parent.right; rightMargin: Theme.m; baseline: name.baseline }
            visible: place.count > 0
            text: place.count; textFormat: Text.PlainText
            font.family: Theme.head; font.pixelSize: 13; color: place.alert ? Theme.bad : Theme.soft
        }
    }
    background: Rectangle {
        radius: Theme.round
        color: place.checked ? Theme.raised : place.hovered ? Theme.hover : "transparent"
        border.width: place.visualFocus ? 2 : 0
        border.color: Theme.mainLine
        Behavior on color { ColorAnimation { duration: Theme.quick } }
    }
    HoverHandler { cursorShape: Qt.PointingHandCursor }
}
