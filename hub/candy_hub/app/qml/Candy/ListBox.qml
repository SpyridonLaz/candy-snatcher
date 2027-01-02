import QtQuick
import QtQuick.Layouts
import QtQuick.Templates as T

// Files one video or post in your own lists.
T.Popup {
    id: box
    property int itemId: 0
    property string title
    function ask(id, name) { itemId = id; title = name; fresh.clear(); open(); rows.currentIndex = 0; rows.mark(); if (rows.count) rows.forceActiveFocus(Qt.TabFocusReason); else fresh.forceActiveFocus() }
    function add() { if (fresh.text.trim()) { lists.make(fresh.text, itemId); fresh.clear() } }
    x: Math.round((parent.width - width) / 2)
    y: Math.round((parent.height - height) / 2)
    width: Math.min(380, parent.width - 2 * Theme.l)
    height: contentItem.implicitHeight + 2 * padding
    padding: Theme.xl
    modal: true
    focus: true
    closePolicy: T.Popup.CloseOnEscape | T.Popup.CloseOnPressOutside
    T.Overlay.modal: Rectangle { color: Theme.shade }
    background: Rectangle { radius: Theme.round; color: Theme.raised; border.color: Theme.line }
    contentItem: ColumnLayout {
        spacing: Theme.m
        Label { Layout.fillWidth: true; text: "Your lists"; strong: true; font.pixelSize: Theme.big }
        Label { Layout.fillWidth: true; text: box.title; soft: true; maximumLineCount: 2; elide: Text.ElideRight }
        ListView {
            id: rows
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(contentHeight, Math.max(Theme.control, box.parent.height - 320))
            visible: count > 0
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            keyNavigationEnabled: true
            // An agent may make a list meanwhile, which moves the others: the mark stays on the same list, not on the same place.
            property int marked: 0
            function mark() { marked = lists.all[currentIndex]?.id ?? 0 }
            onCurrentIndexChanged: Qt.callLater(mark)
            Connections {
                target: lists
                function onChanged() { const n = Array.from(lists.all).findIndex((one) => one.id === rows.marked); if (n >= 0) rows.currentIndex = n }
            }
            T.ScrollBar.vertical: Scroll {}
            model: lists.all.length      // not the lists: they are made anew with every tick, and the place would be lost
            Keys.onSpacePressed: currentItem?.turn()
            Keys.onReturnPressed: currentItem?.turn()
            delegate: T.AbstractButton {
                id: one
                required property int index
                readonly property var about: lists.all[index] ?? ({})
                readonly property bool filed: lists.filed.includes(about.id)
                function turn() { lists.put(about.id, box.itemId, !filed) }
                width: rows.width
                height: Theme.control
                hoverEnabled: true
                focusPolicy: Qt.NoFocus
                Accessible.role: Accessible.CheckBox
                Accessible.name: about.name ?? ""
                Accessible.checked: filed
                onClicked: { rows.currentIndex = index; rows.forceActiveFocus(); turn() }
                background: Rectangle {
                    radius: Theme.round; color: one.hovered ? Theme.hover : "transparent"
                    border.width: one.ListView.isCurrentItem && rows.activeFocus ? 2 : 0; border.color: Theme.mainLine
                }
                contentItem: Item {
                    Rectangle {
                        id: tick
                        x: Theme.s; anchors.verticalCenter: parent.verticalCenter
                        width: 18; height: 18; radius: Theme.round
                        color: one.filed ? Theme.main : "transparent"
                        border.width: one.filed ? 0 : 1; border.color: Theme.soft
                        Text { anchors.centerIn: parent; visible: one.filed; text: "\ue73e"; font.family: Theme.icons; font.pixelSize: 12; color: Theme.mainInk }
                    }
                    Label { anchors { left: tick.right; leftMargin: Theme.m; right: parent.right; rightMargin: Theme.m; verticalCenter: parent.verticalCenter } text: one.about.name ?? ""; elide: Text.ElideRight; wrapMode: Text.NoWrap }
                }
                HoverHandler { cursorShape: Qt.PointingHandCursor }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.s
            Field { id: fresh; Layout.fillWidth: true; maximumLength: lists.longest; placeholderText: "New list"; onAccepted: box.add() }
            Press { text: "Add"; enabled: fresh.text.trim() !== ""; onClicked: box.add() }
        }
        Press { Layout.alignment: Qt.AlignRight; text: "Done"; main: true; onClicked: box.close() }
    }
}
