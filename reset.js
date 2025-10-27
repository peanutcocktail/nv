module.exports = {
  run: [
    {
      when: "{{platform == 'win32'}}",
      method: "shell.run",
      params: {
        path: "app",
        message: [
          "cmd /c rmdir /s /q env || exit /b 0"
        ]
      }
    },
    {
      when: "{{platform != 'win32'}}",
      method: "shell.run",
      params: {
        path: "app",
        message: [
          "rm -rf env || true"
        ]
      }
    }
  ]
}

