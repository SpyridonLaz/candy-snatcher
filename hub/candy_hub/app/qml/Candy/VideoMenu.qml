import QtQuick

// Right click on a video.
CandyMenu {
    id: menu
    property var video: ({})
    property bool playable: true
    property int listId: 0             // the one in sight, to take it out of
    signal play()
    signal remove()
    Choice { glyph: "\ue768"; text: "Play"; visible: menu.playable; onTriggered: menu.play() }
    Choice { glyph: "\ue8fd"; text: "Add to a list…"; onTriggered: lists.ask(menu.video.itemId, menu.video.title) }
    Choice { glyph: "\ue738"; text: "Take out of this list"; visible: menu.listId > 0; onTriggered: lists.put(menu.listId, menu.video.itemId, false) }
    Choice { glyph: "\ue8b7"; text: "Show in folder"; onTriggered: hub.showInFolder(menu.video.itemId) }
    Choice { glyph: "\ue774"; text: "Open the original"; onTriggered: hub.openLink(menu.video.link) }
    Choice { glyph: "\ue77b"; text: "Open the creator's page"; visible: Boolean(menu.video.creator); onTriggered: hub.openCreator(menu.video.itemId) }
    Choice { glyph: "\ue8c8"; text: "Copy link"; onTriggered: hub.copyLink(menu.video.link) }
    Choice { glyph: "\ue74d"; text: "Delete…"; onTriggered: menu.remove() }
}
