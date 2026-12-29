"""Sidebar and control construction. Rendering is exercised in desktop_smoke."""

import unittest
from unittest.mock import Mock, patch

from App import materials


class MaterialTests(unittest.TestCase):
    def setUp(self):
        self.workspace = Mock()
        self.workspace.accessibilityDisplayShouldReduceTransparency.return_value = False
        self.workspace.accessibilityDisplayShouldIncreaseContrast.return_value = False

    def test_accessibility_takes_priority(self):
        self.assertEqual(materials.material_mode(False, self.workspace), "vibrancy")
        self.assertEqual(materials.material_mode(True, self.workspace), "solid")
        self.workspace.accessibilityDisplayShouldReduceTransparency.return_value = True
        self.assertEqual(materials.material_mode(False, self.workspace), "solid")
        self.workspace.accessibilityDisplayShouldReduceTransparency.return_value = False
        self.workspace.accessibilityDisplayShouldIncreaseContrast.return_value = True
        self.assertEqual(materials.material_mode(False, self.workspace), "solid")

    @patch.object(materials, "NS")
    def test_only_the_sidebar_samples_the_window_background(self, kit):
        controls = Mock()
        backdrop = materials.sidebar(controls, materials.material_mode(False, self.workspace))
        self.assertIs(backdrop, kit.NSVisualEffectView.alloc().initWithFrame_.return_value)
        backdrop.setMaterial_.assert_called_once_with(kit.NSVisualEffectMaterialSidebar)
        backdrop.setBlendingMode_.assert_called_once_with(kit.NSVisualEffectBlendingModeBehindWindow)
        backdrop.addSubview_.assert_called_once_with(controls)
        controls.setFrame_.assert_called_once_with(backdrop.bounds())
        kit.NSClassFromString.assert_not_called()

    @patch.object(materials, "NS")
    def test_solid_sidebar_does_not_create_an_effect_view(self, kit):
        controls = Mock()
        rail = materials.sidebar(controls, "solid")
        self.assertIs(rail, kit.NSBox.alloc().initWithFrame_.return_value)
        rail.setFillColor_.assert_called_once_with(kit.NSColor.windowBackgroundColor())
        rail.setCornerRadius_.assert_called_once_with(0)
        rail.addSubview_.assert_called_once_with(controls)
        kit.NSVisualEffectView.alloc.assert_not_called()

    @patch.object(materials, "NS")
    def test_selection_and_toolbar_are_flat_controls_on_all_systems(self, kit):
        frame, button = Mock(), Mock()
        selection = materials.sidebar_selection(frame)
        selection.setCornerRadius_.assert_called_once_with(9)
        selection.setBorderWidth_.assert_called_once_with(0)
        control = materials.toolbar_control(button)
        control.addSubview_.assert_called_once_with(button)
        button.setFrame_.assert_called_once_with(control.bounds())
        button.setAutoresizingMask_.assert_called_once_with(materials.STRETCH)
        kit.NSVisualEffectView.alloc.assert_not_called()
        kit.NSClassFromString.assert_not_called()
