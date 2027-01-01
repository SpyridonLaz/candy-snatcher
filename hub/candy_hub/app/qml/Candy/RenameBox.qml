import QtQuick
import QtQuick.Layouts
import QtQuick.Templates as T

// Gives a site or a collection in the sidebar your own name.
T.Popup {
    id: box
    property var about: ({})         // {name, original}
    signal named(string name)
    function ask(what) { about = what; field.text = what.name; open(); field.forceActiveFocus(); field.selectAll() }
    function save() { const name = field.text; close(); named(name) }
    width: 300
    height: contentItem.implicitHeight + 2 * padding
    padding: Theme.m
    margins: Theme.s
    modal: true
    dim: false
    focus: true
    closePolicy: T.Popup.CloseOnEscape | T.Popup.CloseOnPressOutside
    background: Rectangle { radius: Theme.round; color: Theme.raised; border.color: Theme.line }
    contentItem: ColumnLayout {
        spacing: Theme.m
        T.TextField {
            id: field
            Layout.fillWidth: true
            implicitHeight: Theme.control
            leftPadding: Theme.m; rightPadding: Theme.m
            verticalAlignment: TextInput.AlignVCenter
            maximumLength: 200
            font.family: Theme.body; font.pixelSize: Theme.normal
            color: Theme.text
            selectionColor: Theme.main; selectedTextColor: Theme.mainInk
            selectByMouse: true
            Accessible.name: "Name"
            background: Rectangle { radius: Theme.round; color: Theme.back; border.width: field.activeFocus ? 2 : 1; border.color: field.activeFocus ? Theme.mainLine : Theme.line }
            onAccepted: box.save()
        }
        Label {
            Layout.fillWidth: true
            visible: (box.about.original ?? "") !== box.about.name
            text: `Original name: ${box.about.original ?? ""}`
            soft: true; font.pixelSize: Theme.small
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.s
            Press { text: "Use original"; visible: (box.about.original ?? "") !== box.about.name; onClicked: { field.text = ""; box.save() } }
            Item { Layout.fillWidth: true }
            Press { text: "Save"; main: true; onClicked: box.save() }
        }
    }
}
