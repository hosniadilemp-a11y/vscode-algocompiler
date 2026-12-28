const path = require('node:path');
const { runTests } = require('@vscode/test-electron');
runTests({
    extensionDevelopmentPath: path.resolve(__dirname, '..'),
    extensionTestsPath: path.resolve(__dirname, 'suite.cjs'),
    launchArgs: ['--disable-extensions', '--disable-workspace-trust', '--disable-gpu',
        path.resolve(__dirname, '..', 'test_chapters')]
}).catch(error => { console.error(error); process.exitCode = 1; });
