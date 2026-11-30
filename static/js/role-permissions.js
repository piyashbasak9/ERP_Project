(function () {
    'use strict';

    function boxes(module) {
        return Array.from(module.querySelectorAll('input[name="url_permissions"]'));
    }

    function refresh(builder) {
        var total = 0;
        var selected = 0;
        builder.querySelectorAll('[data-perm-module]').forEach(function (module) {
            var all = boxes(module);
            var checked = all.filter(function (box) { return box.checked; }).length;
            var toggle = module.querySelector('[data-perm-module-all]');
            toggle.checked = all.length > 0 && checked === all.length;
            toggle.indeterminate = checked > 0 && checked < all.length;
            module.querySelector('[data-perm-count]').textContent = checked + '/' + all.length;
            total += all.length;
            selected += checked;
        });
        var label = builder.querySelector('[data-perm-total]');
        if (label) { label.textContent = selected + ' of ' + total + ' selected'; }
    }

    function filter(builder, term) {
        term = term.trim().toLowerCase();
        var anyVisible = false;
        builder.querySelectorAll('[data-perm-workspace]').forEach(function (workspace) {
            var workspaceVisible = false;
            workspace.querySelectorAll('[data-perm-module]').forEach(function (module) {
                var moduleName = module.querySelector('.perm-module-name').textContent.toLowerCase();
                var moduleMatch = term === '' || moduleName.indexOf(term) !== -1;
                var visible = 0;
                module.querySelectorAll('[data-perm-route]').forEach(function (route) {
                    var show = moduleMatch || route.getAttribute('data-perm-route').indexOf(term) !== -1;
                    route.hidden = !show;
                    if (show) { visible += 1; }
                });
                module.hidden = visible === 0;
                if (visible > 0) {
                    workspaceVisible = true;
                    if (term !== '') { module.classList.remove('is-collapsed'); }
                }
            });
            workspace.hidden = !workspaceVisible;
            anyVisible = anyVisible || workspaceVisible;
        });
        builder.querySelector('[data-perm-empty]').hidden = anyVisible;
    }

    function setFold(module, collapsed) {
        module.classList.toggle('is-collapsed', collapsed);
        var button = module.querySelector('[data-perm-fold]');
        if (button) { button.setAttribute('aria-expanded', collapsed ? 'false' : 'true'); }
    }

    function visibleBoxes(scope) {
        return boxes(scope).filter(function (box) {
            return !box.closest('[data-perm-route]').hidden;
        });
    }

    document.addEventListener('change', function (event) {
        var builder = event.target.closest && event.target.closest('[data-perm-builder]');
        if (!builder) { return; }
        if (event.target.matches('[data-perm-module-all]')) {
            var module = event.target.closest('[data-perm-module]');
            var checked = event.target.checked;
            visibleBoxes(module).forEach(function (box) { box.checked = checked; });
        }
        refresh(builder);
    });

    document.addEventListener('input', function (event) {
        if (event.target.matches && event.target.matches('[data-perm-search]')) {
            filter(event.target.closest('[data-perm-builder]'), event.target.value);
        }
    });

    document.addEventListener('keydown', function (event) {
        if (event.key === 'Enter' && event.target.matches && event.target.matches('[data-perm-search]')) {
            event.preventDefault();
        }
    });

    document.addEventListener('click', function (event) {
        var builder = event.target.closest && event.target.closest('[data-perm-builder]');
        if (!builder) { return; }
        var all = event.target.closest('[data-perm-all]');
        if (all) {
            var value = all.getAttribute('data-perm-all') === '1';
            visibleBoxes(builder).forEach(function (box) { box.checked = value; });
            refresh(builder);
            return;
        }
        var collapse = event.target.closest('[data-perm-collapse]');
        if (collapse) {
            var fold = collapse.getAttribute('data-perm-collapse') === '1';
            builder.querySelectorAll('[data-perm-module]').forEach(function (module) { setFold(module, fold); });
            return;
        }
        var button = event.target.closest('[data-perm-fold]');
        if (button) {
            var module = button.closest('[data-perm-module]');
            setFold(module, !module.classList.contains('is-collapsed'));
        }
    });

    function init() {
        document.querySelectorAll('[data-perm-builder]:not([data-perm-ready])').forEach(function (builder) {
            builder.setAttribute('data-perm-ready', '1');
            refresh(builder);
        });
    }

    new MutationObserver(function (records) {
        for (var i = 0; i < records.length; i += 1) {
            for (var j = 0; j < records[i].addedNodes.length; j += 1) {
                var node = records[i].addedNodes[j];
                if (node.nodeType === 1 && (node.matches('[data-perm-builder]') || node.querySelector('[data-perm-builder]'))) {
                    init();
                    return;
                }
            }
        }
    }).observe(document.documentElement, { childList: true, subtree: true });
    document.addEventListener('DOMContentLoaded', init);
    document.addEventListener('turbo:load', init);
})();
