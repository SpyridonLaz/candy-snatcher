import QtQuick
import QtQuick.Layouts
import QtQuick.Templates as T

// Gives a site or a list in the sidebar your own name. A list can also be made or deleted here.
T.Popup {
    id: box
    property var about: ({})         // {name}; a site also {original}, a list {title, longest, removable}
    property bool sure: false        // the second click deletes
    readonly property bool renamed: (about.original ?? about.name) !== about.name
    signal named(string name)
    signal removed()
    function ask(what) { about = what; sure = false; field.text = what.name; open(); field.forceActiveFocus(); field.selectAll() }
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
        Label { Layout.fillWidth: true; visible: text !== ""; text: box.about.title ?? ""; strong: true }
        Field {
            id: field
            Layout.fillWidth: true
            maximumLength: box.about.longest ?? 200
            onAccepted: box.save()
        }
        Label {
            Layout.fillWidth: true
            visible: box.renamed
            text: `Original name: ${box.about.original ?? ""}`
            soft: true; font.pixelSize: Theme.small
        }
        Label { Layout.fillWidth: true; visible: box.sure; text: "Only the list goes. Its videos and pictures stay in your library."; soft: true; font.pixelSize: Theme.small }
        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.s
            Press { text: "Use original"; visible: box.renamed; onClicked: { field.text = ""; box.save() } }
            Press { visible: box.about.removable ?? false; text: box.sure ? "Yes, delete it" : "Delete list"; quiet: !box.sure; onClicked: if (box.sure) { box.close(); box.removed() } else box.sure = true }
            Item { Layout.fillWidth: true }
            Press { text: "Save"; main: true; onClicked: box.save() }
        }
    }
}
