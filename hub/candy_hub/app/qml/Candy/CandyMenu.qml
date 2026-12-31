import QtQuick
import QtQuick.Templates as T

T.Menu {
    id: menu
    property bool ticks: false   // leaves room for a tick in front of the choices
    margins: Theme.s
    padding: 6
    implicitWidth: Math.max(200, contentItem.implicitWidth + 2 * padding)
    implicitHeight: contentHeight + 2 * padding
    contentItem: ListView {
        implicitHeight: contentHeight
        implicitWidth: {
            let widest = 0
            for (let n = 0; n < menu.count; n++) widest = Math.max(widest, menu.itemAt(n)?.implicitWidth ?? 0)
            return widest
        }
        model: menu.contentModel
        interactive: false
        currentIndex: menu.currentIndex
    }
    background: Rectangle { radius: Theme.round; color: Theme.raised; border.color: Theme.line }
    delegate: Choice {}
    enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.quick } }
    exit: Transition { NumberAnimation { property: "opacity"; to: 0; duration: Theme.quick } }
}
