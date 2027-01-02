import QtQuick
import QtQuick.Layouts
import QtQuick.Templates as T

// Asks before a saved video or post goes to the Recycle Bin.
T.Popup {
    id: box
    property var video: ({})
    readonly property int pictures: (video.pictures || []).length
    signal agreed(int itemId)
    function ask(what) { if (what.itemId === undefined) return; video = what; open(); yes.forceActiveFocus(Qt.TabFocusReason) }
    x: Math.round((parent.width - width) / 2)
    y: Math.round((parent.height - height) / 2)
    width: Math.min(420, parent.width - 2 * Theme.l)
    height: contentItem.implicitHeight + 2 * padding
    padding: Theme.xl
    modal: true
    focus: true
    closePolicy: T.Popup.CloseOnEscape | T.Popup.CloseOnPressOutside
    T.Overlay.modal: Rectangle { color: Theme.shade }
    background: Rectangle { radius: Theme.round; color: Theme.raised; border.color: Theme.line }
    contentItem: ColumnLayout {
        spacing: Theme.m
        Label {
            Layout.fillWidth: true
            text: box.pictures > 1 ? `Delete these ${box.pictures} pictures?` : box.pictures ? "Delete this picture?" : "Delete this video?"
            strong: true; font.pixelSize: Theme.big
        }
        Label { Layout.fillWidth: true; text: box.video.title || ""; maximumLineCount: 2; elide: Text.ElideRight }
        Label {
            Layout.fillWidth: true
            text: `${box.pictures > 1 ? "The files go" : "The file goes"} to the Recycle Bin. Candy Snatcher won't download it again unless you bring it back under Downloads, Skipped. Copies in a backup stay.`
            soft: true
        }
        RowLayout {
            Layout.fillWidth: true
            Layout.topMargin: Theme.s
            spacing: Theme.s
            Item { Layout.fillWidth: true }
            Press { text: "Keep"; onClicked: box.close(); Keys.onReturnPressed: click(); Keys.onEnterPressed: click() }
            Press {
                id: yes
                text: "Delete"; main: true
                onClicked: { const itemId = box.video.itemId; box.close(); box.agreed(itemId) }
                Keys.onReturnPressed: click(); Keys.onEnterPressed: click()
            }
        }
    }
}
