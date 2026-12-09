# Security policy

## Reporting a vulnerability

Please report security problems privately, through GitHub: open the repository's **Security** tab and choose **Report a vulnerability**. Do not open a public issue.

Useful things to include: the Antumbra version, a minimal trace file that shows the problem (with any real user data removed), and what you expected to happen.

You should get a first reply within a week.

## What counts

Antumbra reads production traces that can contain user data. Its promise is that attribute values (prompts, messages, tool arguments, input and output values) are never stored or printed. Any way to make such a value reach Antumbra's output, error messages or files is a security bug. So is any way for trace content to control the terminal.

## Supported versions

Only the latest release gets fixes while the project is pre-1.0.
