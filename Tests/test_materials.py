"""API selection tests. Actual AppKit rendering is checked in desktop_smoke."""

import unittest
from unittest.mock import Mock, patch

from App import materials


class MaterialTests(unittest.TestCase):
    def setUp(self):
        self.workspace = Mock()
        self.workspace.accessibilityDisplayShouldReduceTransparency.return_value = False
        self.workspace.accessibilityDisplayShouldIncreaseContrast.return_value = False

    @patch.object(materials, "glass_class")
    def test_accessibility_takes_priority(self, resolve):
        self.assertEqual(materials.material_mode(True, self.workspace), "solid")
        self.workspace.accessibilityDisplayShouldReduceTransparency.return_value = True
        self.assertEqual(materials.material_mode(False, self.workspace), "solid")
        self.workspace.accessibilityDisplayShouldReduceTransparency.return_value = False
        self.workspace.accessibilityDisplayShouldIncreaseContrast.return_value = True
        self.assertEqual(materials.material_mode(False, self.workspace), "solid")
        resolve.assert_not_called()

    @patch.object(materials, "NS")
    def test_old_system_or_missing_api_uses_vibrancy(self, kit):
        available = kit.NSProcessInfo.processInfo().isOperatingSystemAtLeastVersion_
        available.return_value = False
        self.assertEqual(materials.material_mode(False, self.workspace), "vibrancy")
        available.assert_called_once_with((26, 0, 0))
        kit.NSClassFromString.assert_not_called()
        available.return_value = True
        kit.NSClassFromString.return_value = None
        self.assertEqual(materials.material_mode(False, self.workspace), "vibrancy")
        kit.NSClassFromString.return_value = Mock()
        kit.NSClassFromString.return_value.instancesRespondToSelector_.return_value = False
        self.assertEqual(materials.material_mode(False, self.workspace), "vibrancy")

    @patch.object(materials, "NS")
    def test_glass_follows_the_selection_and_leaves_the_sidebar_flush(self, kit):
        controls = Mock()
        backdrop = materials.surface(controls, "liquid", sidebar=True)
        self.assertIs(backdrop, kit.NSVisualEffectView.alloc().initWithFrame_.return_value)
        backdrop.setBlendingMode_.assert_called_once_with(kit.NSVisualEffectBlendingModeBehindWindow)
        backdrop.addSubview_.assert_called_once_with(controls)
        controls.setFrame_.assert_called_once_with(backdrop.bounds())
        kit.NSClassFromString.assert_not_called()

        frame = Mock()
        frame.size.height = 38
        selection = materials.sidebar_selection(frame, "liquid")
        kit.NSClassFromString.assert_called_once_with("NSGlassEffectView")
        glass = kit.NSClassFromString.return_value.alloc()
        glass.initWithFrame_.assert_called_once_with(frame)
        self.assertIs(selection, glass.initWithFrame_.return_value)
        selection.setCornerRadius_.assert_called_once_with(19)
        selection.setTintColor_.assert_not_called()

    @patch.object(materials, "NS")
    def test_supported_api_receives_the_controls_as_content(self, kit):
        glass, container = Mock(), Mock()
        kit.NSClassFromString.side_effect = {
            "NSGlassEffectView": glass, "NSGlassEffectContainerView": container,
        }.__getitem__
        mode = materials.material_mode(False, self.workspace)
        self.assertEqual(mode, "liquid")
        control, group = Mock(), Mock()
        control.frame().size.height = 38
        effect = materials.surface(control, mode)
        self.assertIs(effect, glass.alloc().initWithFrame_.return_value)
        effect.setCornerRadius_.assert_called_once_with(19)
        effect.setContentView_.assert_called_once_with(control)
        effect.setTintColor_.assert_not_called()
        wrapper = materials.action_group(group, mode)
        self.assertIs(wrapper, container.alloc().initWithFrame_.return_value)
        wrapper.setContentView_.assert_called_once_with(group)
        kit.NSVisualEffectView.alloc.assert_not_called()
