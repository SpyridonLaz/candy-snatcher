import QtQuick
import QtQuick.Templates as T

T.TextField {
    id: field
    implicitWidth: 260
    implicitHeight: Theme.control
    leftPadding: 38; rightPadding: 34
    verticalAlignment: TextInput.AlignVCenter
    font.family: Theme.body; font.pixelSize: Theme.normal
    color: Theme.text
    selectionColor: Theme.main; selectedTextColor: Theme.mainInk
    placeholderTextColor: Theme.soft
    selectByMouse: true
    hoverEnabled: true
    Accessible.name: placeholderText
    Keys.onEscapePressed: (event) => { if (text) clear(); else { focus = false; event.accepted = false } }
    background: Rectangle {
        radius: Theme.round
        color: field.hovered && !field.activeFocus ? Theme.hover : Theme.raised
        border.width: field.activeFocus ? 2 : 1
        border.color: field.activeFocus ? Theme.mainLine : Theme.line
        Text { x: 13; anchors.verticalCenter: parent.verticalCenter; text: "\ue721"; font.family: Theme.icons; font.pixelSize: 15; color: Theme.soft }
    }
    Label {
        x: field.leftPadding
        anchors.verticalCenter: parent.verticalCenter
        visible: !field.text && !field.preeditText
        width: field.width - x - Theme.m
        text: field.placeholderText; soft: true; wrapMode: Text.NoWrap; elide: Text.ElideRight
    }
    IconButton {
        visible: field.text !== ""
        anchors { right: parent.right; rightMargin: 4; verticalCenter: parent.verticalCenter }
        side: 28; glyph: "\ue711"; text: "Clear the search"
        onClicked: { field.clear(); field.forceActiveFocus() }
    }
}
