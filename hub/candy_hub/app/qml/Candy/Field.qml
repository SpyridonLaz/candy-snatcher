import QtQuick
import QtQuick.Templates as T

// A line of text to fill in.
T.TextField {
    id: field
    implicitHeight: Theme.control
    implicitWidth: 200
    leftPadding: Theme.m; rightPadding: Theme.m
    verticalAlignment: TextInput.AlignVCenter
    font.family: Theme.body; font.pixelSize: Theme.normal
    color: Theme.text
    placeholderTextColor: Theme.soft
    selectionColor: Theme.main; selectedTextColor: Theme.mainInk
    selectByMouse: true
    Accessible.name: placeholderText || "Name"
    background: Rectangle { radius: Theme.round; color: Theme.back; border.width: field.activeFocus ? 2 : 1; border.color: field.activeFocus ? Theme.mainLine : Theme.line }
    Label { x: field.leftPadding; anchors.verticalCenter: parent.verticalCenter; visible: !field.text && !field.preeditText; text: field.placeholderText; soft: true }
}
