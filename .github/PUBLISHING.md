# PyPI Publishing Setup

This document explains how to set up automated publishing to PyPI for the `mcp-dabmusic` package.

## Prerequisites

### 1. PyPI Account Setup
1. Create accounts on both [PyPI](https://pypi.org/) and [TestPyPI](https://test.pypi.org/)
2. Enable 2FA on both accounts
3. Create API tokens for both environments

### 2. GitHub Repository Setup
1. Configure Trusted Publishing on PyPI/TestPyPI:
   - Go to your PyPI account settings → Publishing → Add a new pending publisher
   - **Owner**: `yanyaoer` (your GitHub username)
   - **Repository name**: `mcp-dabmusic`
   - **Workflow name**: `publish-pypi.yml`
   - **Environment name**: `pypi` (for PyPI) / `testpypi` (for TestPyPI)

2. Create GitHub Environments:
   - Go to your repo → Settings → Environments
   - Create `pypi` environment for production releases
   - Create `testpypi` environment for testing
   - Add protection rules as needed (e.g., require manual approval)

## Publishing Workflows

### Automatic Publishing

The package will be automatically published in these scenarios:

1. **Release Creation**: When you create a release through GitHub UI
2. **Version Tags**: When you push a tag like `v1.0.0`
   - Production tags (no suffix): Published to PyPI
   - Pre-release tags (with suffix like `v1.0.0-alpha`): Published to TestPyPI

### Manual Publishing

Use the workflow dispatch feature:

1. Go to Actions → "Publish to PyPI"
2. Click "Run workflow"
3. Choose the environment (testpypi/pypi)
4. Optionally specify a version
5. Click "Run workflow"

### Release Creation Workflow

Use the dedicated release workflow:

1. Go to Actions → "Release"
2. Click "Run workflow"
3. Enter the version number (e.g., `0.2.0`)
4. Check "prerelease" if this is a pre-release
5. Click "Run workflow"

This will:
- Update the version in `pyproject.toml`
- Create a git tag
- Generate a GitHub release with changelog
- Automatically trigger PyPI publishing

## Version Management

### Semantic Versioning
The package follows [Semantic Versioning](https://semver.org/):
- `MAJOR.MINOR.PATCH` (e.g., `1.0.0`)
- Pre-releases: `MAJOR.MINOR.PATCH-SUFFIX` (e.g., `1.0.0-alpha.1`)

### Version Update Process
1. Manual: Edit `pyproject.toml` directly
2. Automated: Use the release workflow
3. The version in `pyproject.toml` is the source of truth

## Testing Before Release

### Local Testing
```bash
# Build the package
python -m build

# Check the package
python -m twine check dist/*

# Test installation
pip install dist/*.whl
```

### TestPyPI Testing
```bash
# Install from TestPyPI
pip install --index-url https://test.pypi.org/simple/ mcp-dabmusic

# Test functionality
mcp-dabmusic --help
```

## Troubleshooting

### Common Issues

1. **Trusted Publishing Setup**: Ensure the GitHub repository, workflow name, and environment names match exactly
2. **Version Conflicts**: PyPI doesn't allow re-uploading the same version. Increment the version number.
3. **Environment Protection**: Check if your GitHub environments require manual approval
4. **Workflow Permissions**: Ensure the workflow has `id-token: write` permission for trusted publishing

### Debug Steps

1. Check the Actions logs for detailed error messages
2. Verify the package builds correctly locally
3. Test with TestPyPI first before publishing to PyPI
4. Ensure all required metadata is present in `pyproject.toml`

## Security Notes

- **Never commit API tokens** to the repository
- Use GitHub's trusted publishing instead of API tokens
- Enable 2FA on PyPI accounts
- Use environment protection rules for production releases
- Regularly rotate any API tokens if used

## Package Information

- **Package Name**: `mcp-dabmusic`
- **PyPI URL**: https://pypi.org/project/mcp-dabmusic/
- **TestPyPI URL**: https://test.pypi.org/project/mcp-dabmusic/
- **Installation**: `pip install mcp-dabmusic`