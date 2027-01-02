-- MiraPGL Neovim filetype + LSP setup
vim.filetype.add({ extension = { mj = 'mirapgl' } })
vim.api.nvim_create_autocmd('FileType', {
  pattern = 'mirapgl',
  callback = function(ev)
    vim.lsp.start({
      name = 'mirapgl',
      cmd = { 'mirapgl-lsp' },
      root_dir = vim.fs.root(ev.buf, { '.git', 'pyproject.toml' }),
    })
  end,
})
