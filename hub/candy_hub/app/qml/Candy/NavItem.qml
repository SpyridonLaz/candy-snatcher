import QtQuick
import QtQuick.Templates as T

// A place in the sidebar: an icon or a candy, a name and a count. A group folds, and names can be editable.
T.AbstractButton {
    id: place
    property string glyph
    property color candy: "transparent"
    property int count: -1
    property bool alert: false
    property bool group: false       // a site, with its collections below it
    property bool folds: false       // it has something to fold away
    property bool folded: false
    property bool editable: false
    property int inset: 0
    signal foldWanted(bool wanted)
    signal renameWanted()
    implicitHeight: 38
    hoverEnabled: true
    focusPolicy: Qt.TabFocus
    checkable: false
    Accessible.role: Accessible.Button
    Accessible.name: count >= 0 ? `${text}, ${count}` : text
    Keys.onPressed: (event) => {
        if (event.key === Qt.Key_F2 && editable) renameWanted()
        else if (event.key === Qt.Key_Left && folds) foldWanted(true)
        else if (event.key === Qt.Key_Right && folds) foldWanted(false)
        else return
        event.accepted = true
    }

    contentItem: Item {
        Text {
            visible: place.glyph !== ""
            x: 12; anchors.verticalCenter: parent.verticalCenter
            text: place.glyph; font.family: Theme.icons; font.pixelSize: 16; color: Theme.text
        }
        Item {   // folds the group
            visible: place.folds
            width: 38; height: parent.height
            Text {
                anchors.centerIn: parent
                text: place.folded ? "\ue76c" : "\ue70d"; font.family: Theme.icons; font.pixelSize: 12
                color: chevron.hovered ? Theme.text : Theme.soft
            }
            HoverHandler { id: chevron }
            TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: place.foldWanted(!place.folded) }
        }
        Rectangle {   // the collection's candy
            visible: place.glyph === "" && !place.group
            x: 13 + place.inset; anchors.verticalCenter: parent.verticalCenter
            width: 14; height: 14; radius: 5; color: place.candy
        }
        Label {
            id: name
            anchors { left: parent.left; leftMargin: 40 + place.inset; right: number.left; rightMargin: Theme.s; verticalCenter: parent.verticalCenter }
            text: place.text; strong: place.checked || place.group; elide: Text.ElideRight; wrapMode: Text.NoWrap
        }
        Text {
            id: number
            anchors { right: parent.right; rightMargin: Theme.m; baseline: name.baseline }
            visible: place.count > 0 && !pencil.visible
            text: place.count; textFormat: Text.PlainText
            font.family: Theme.head; font.pixelSize: 13; color: place.alert ? Theme.bad : Theme.soft
        }
        IconButton {
            id: pencil
            visible: place.editable && (place.hovered || place.visualFocus)
            anchors { right: parent.right; rightMargin: 5; verticalCenter: parent.verticalCenter }
            side: 28; glyph: "\ue70f"; text: "Rename"; keys: "F2"
            focusPolicy: Qt.NoFocus
            onClicked: place.renameWanted()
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
    TapHandler { acceptedButtons: Qt.RightButton; enabled: place.editable; onTapped: place.renameWanted() }
}
