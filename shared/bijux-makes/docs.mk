# Documentation targets are owned by bijux-ui and loaded only when selected.
ifeq ($(strip $(BIJUX_UI_ROOT)),)
  $(error Documentation targets require BIJUX_UI_ROOT to name the accepted bijux-ui checkout)
endif
bijux_docs_empty :=
bijux_docs_space := $(bijux_docs_empty) $(bijux_docs_empty)
include $(subst $(bijux_docs_space),\$(bijux_docs_space),$(BIJUX_UI_ROOT))/v1/makes/common/docs.mk
