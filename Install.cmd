@echo off
setlocal DisableDelayedExpansion
set "DC_ACTION=install"
"%~dp0scripts\setup.cmd" %*
