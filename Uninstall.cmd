@echo off
setlocal DisableDelayedExpansion
set "DC_ACTION=uninstall"
"%~dp0scripts\setup.cmd" %*
