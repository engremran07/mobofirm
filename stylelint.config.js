// Bootstrap and AdminLTE still require Sass's legacy import API in this seam.
export default {
  extends: ["stylelint-config-standard-scss"],
  ignoreFiles: ["frontend/src/admin/styles/_bootstrap.scss"],
  rules: {
    "color-hex-length": "long",
    "selector-class-pattern": [
      "^[a-z][a-z0-9]*(?:-[a-z0-9]+)*(?:(?:__|--)[a-z0-9]+(?:-[a-z0-9]+)*)*$",
    ],
  },
};
