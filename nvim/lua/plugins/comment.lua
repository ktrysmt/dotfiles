return {
  'numToStr/Comment.nvim',
  keys = {
    { 'gcc', mode = { "n", "x" } },
    { 'gb',  mode = { "x" } },
  },
  config = function()
    require('Comment').setup()

    -- nvim 0.12: get_parser() returns nil instead of throwing when no parser exists
    -- https://github.com/numToStr/Comment.nvim/pull/518
    local ft = require('Comment.ft')
    local calculate = ft.calculate
    rawset(ft, 'calculate', function(ctx)
      if not vim.treesitter.get_parser(0) then
        return ft.get(vim.bo.filetype, ctx.ctype)
      end
      return calculate(ctx)
    end)

    vim.keymap.set('x', 'gcc', '<Plug>(comment_toggle_linewise_visual)')
  end
}
